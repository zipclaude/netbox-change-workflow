# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""Workflow, answers and automatic N/A (database)."""
from django.conf import settings
from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings
from django.urls import reverse

from core.models import ObjectType
from extras.models import JournalEntry
from tenancy.models import Tenant
from users.models import Group, ObjectPermission, User

from netbox_change_workflow import answers, roles, workflow
from netbox_change_workflow.models import (
    Change,
    ChangeTemplate,
    ChecklistTemplateItem,
    ChoiceList,
    ChoiceListItem,
    TemplateQuestion,
)

CONFIG = {**settings.PLUGINS_CONFIG, 'netbox_change_workflow': {
    'role_groups': {'approver': ['Admins'], 'executor': ['Admins'], 'verifier': ['Admins']},
    'evidence_validators': {}, 'secret_patterns': [],
}}


@override_settings(PLUGINS_CONFIG=CONFIG)
class WorkflowBase(TestCase):
    """Users, roles and a small «New VM» template shared by the test classes."""

    @classmethod
    def setUpTestData(cls):
        ot = ObjectType.objects.get_for_model(Change)
        admins = Group.objects.create(name='Admins')

        def user(name, actions, group=None):
            u = User.objects.create_user(username=name)
            p = ObjectPermission.objects.create(name=name, actions=actions)
            p.object_types.set([ot])
            p.users.add(u)
            if group:
                u.groups.add(group)
            return u

        cls.requester = user('req', ['view', 'add', 'change'])
        cls.admin1 = user('adm1', ['view', 'approve', 'execute', 'verify'], admins)
        cls.admin2 = user('adm2', ['view', 'approve', 'execute', 'verify'], admins)
        cls.outsider = user('out', ['view', 'approve', 'execute', 'verify'])
        cls.tenant = Tenant.objects.create(name='Acme', slug='acme')

        cls.template = ChangeTemplate.objects.create(
            name='New VM', title_template='New VM – {A2} – {B1|short}', default_rollback_plan='Delete the VM')
        yes_no = ChoiceList.objects.create(name='Yes/No')
        for v in ('Yes', 'No'):
            ChoiceListItem.objects.create(choice_list=yes_no, value=v)
        q = {'template': cls.template, 'section': 'A'}
        TemplateQuestion.objects.create(code='A2', label='Tenant', type='tenant', required=True, target='tenant',
                                        position=1, **q)
        TemplateQuestion.objects.create(code='B1', label='Function', type='select', choices='app – App\nweb – Web',
                                        required=True, position=2, **q)
        TemplateQuestion.objects.create(code='E1', label='Backup', type='select', choice_list=yes_no, required=True,
                                        default='Yes', position=3, **q)
        TemplateQuestion.objects.create(code='E2', label='Product', type='text', required=True, condition='E1 = Yes',
                                        position=4, **q)
        disk_types = ChoiceList.objects.create(name='Disk types')
        for v in ('SSD', 'HDD'):
            ChoiceListItem.objects.create(choice_list=disk_types, value=v)
        TemplateQuestion.objects.create(code='C6', label='Disks', type='table', position=5, table={
            'columns': [{'name': 'type', 'label': 'Type', 'type': 'select', 'list': 'Disk types', 'required': True},
                        {'name': 'gb', 'label': 'Size', 'type': 'integer', 'required': True, 'suffix': 'GB'},
                        {'name': 'mount', 'label': 'Mount', 'pattern': r'(?i:[a-z]:?)|/\S*',
                         'pattern_message': 'bad mount'}],
            'first_row': 'System', 'row_label': 'Disk', 'min_rows': 1}, **q)
        for pos, (code, perf, na_when) in enumerate((('1.1', 'executor', ''), ('7.1', 'executor', 'E1 = No'),
                                                     ('9.1', 'verifier', ''))):
            ChecklistTemplateItem.objects.create(template=cls.template, phase='P', code=code, title=code,
                                                 performer=perf, na_when=na_when, position=pos)

    def make_change(self, **raw):
        data = answers.validate(self.template, {'A2': self.tenant.pk, 'B1': 'app – App', **raw})
        change = Change(template=self.template, requester=self.requester, answers=data)
        answers.apply_targets(change, data)
        change.save()
        return change



@override_settings(PLUGINS_CONFIG=CONFIG)
class WorkflowTests(WorkflowBase):

    def test_answers_title_targets_defaults(self):
        change = self.make_change(E1='No')
        self.assertEqual(change.title, 'New VM – Acme – app')
        self.assertEqual(change.tenant, self.tenant)
        self.assertEqual(change.rollback_plan, 'Delete the VM')
        self.assertEqual(change.answers['A2'], {'id': self.tenant.pk, 'display': 'Acme'})
        self.assertEqual(change.checklist.count(), 3)

    def test_disk_table(self):
        base = {'A2': self.tenant.pk, 'B1': 'app – App', 'E1': 'No'}
        rows = [{'type': 'SSD', 'gb': '80', 'mount': 'C:'}, {'type': '', 'gb': '', 'mount': ''},
                {'type': 'HDD', 'gb': 500, 'mount': '/data'}]
        data = answers.validate(self.template, {**base, 'C6': rows})
        self.assertEqual(data['C6'], [{'type': 'SSD', 'gb': 80, 'mount': 'C:'}, {'type': 'HDD', 'gb': 500,
                                                                                 'mount': '/data'}])
        q = self.template.questions.get(code='C6')
        self.assertEqual(answers.display(data['C6'], q), 'System: SSD · 80 GB · C:\nDisk 2: HDD · 500 GB · /data')
        for bad in ([{'type': 'NVMe', 'gb': 80}], [{'type': 'SSD', 'gb': 0}], [{'type': 'SSD'}],
                    [{'type': 'SSD', 'gb': 80, 'mount': 'dati'}], [{'type': 'SSD', 'gb': 80, 'mount': 'pwd=x1'}],
                    {'type': 'SSD'}):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                answers.validate(self.template, {**base, 'C6': bad})
        self.assertEqual(answers.rows_from({'q_C6-1-gb': '5', 'q_C6-0-gb': '9', 'other': 'x'}, 'q_C6'),
                         [{'gb': '9'}, {'gb': '5'}])

    def test_table_definition_errors(self):
        self.assertTrue(answers.table_definition_errors({}))
        self.assertTrue(answers.table_definition_errors({'columns': [{'name': 'a', 'type': 'select'}]}))
        self.assertTrue(answers.table_definition_errors({'columns': [{'name': 'a', 'list': 'missing'}]}))
        self.assertFalse(answers.table_definition_errors({'columns': [{'name': 'a', 'label': 'A'}]}))

    def test_validation(self):
        with self.assertRaises(ValidationError):  # E2 required when E1 = Yes
            answers.validate(self.template, {'A2': self.tenant.pk, 'B1': 'app – App', 'E1': 'Yes'})
        with self.assertRaises(ValidationError):  # value outside the choices
            answers.validate(self.template, {'A2': self.tenant.pk, 'B1': 'db – Database', 'E1': 'No'})
        with self.assertRaises(ValidationError):  # unknown question
            answers.validate(self.template, {'A2': self.tenant.pk, 'B1': 'app – App', 'E1': 'No', 'Z9': 1})
        with self.assertRaises(ValidationError):  # credential in an answer
            answers.validate(self.template, {'A2': self.tenant.pk, 'B1': 'app – App', 'E2': 'password=x1'})
        data = answers.validate(self.template, {'A2': self.tenant.pk, 'B1': 'app – App', 'E1': 'No', 'E2': 'kept?'})
        self.assertNotIn('E2', data)  # hidden question dropped

    def test_inactive_value_kept_only_for_existing_answer(self):
        ChoiceListItem.objects.filter(value='No').update(is_active=False)
        raw = {'A2': self.tenant.pk, 'B1': 'app – App', 'E1': 'No'}
        with self.assertRaises(ValidationError):
            answers.validate(self.template, raw)
        self.assertEqual(answers.validate(self.template, raw, stored={'E1': 'No'})['E1'], 'No')

    def test_auto_na_set_and_undone(self):
        change = self.make_change(E1='No')
        item = change.checklist.get(code='7.1')
        self.assertEqual((item.status, item.auto_na), ('na', True))
        change.answers = answers.validate(self.template, {'A2': self.tenant.pk, 'B1': 'app – App', 'E1': 'Yes',
                                                          'E2': 'Veeam'})
        change.save()
        item.refresh_from_db()
        self.assertEqual((item.status, item.auto_na, item.na_reason), ('todo', False, ''))

    def test_full_flow_with_roles_and_four_eyes(self):
        change = self.make_change(E1='No')
        workflow.transition(change, 'submit', self.requester)
        self.assertNotIn('approve', [t.name for t in workflow.available_transitions(change, self.outsider)])
        with self.assertRaises(PermissionDenied):
            workflow.transition(change, 'approve', self.outsider)
        workflow.transition(change, 'approve', self.admin1)
        workflow.transition(change, 'start', self.admin1)
        with self.assertRaises(ValidationError):
            workflow.transition(change, 'to_verification', self.admin1)  # 1.1 still open
        workflow.update_checklist_item(change.checklist.get(code='1.1'), self.admin1, 'done')
        workflow.transition(change, 'to_verification', self.admin1)
        with self.assertRaises(ValidationError):  # the executor cannot verify
            workflow.update_checklist_item(change.checklist.get(code='9.1'), self.admin1, 'done')
        workflow.update_checklist_item(change.checklist.get(code='9.1'), self.admin2, 'done')
        with self.assertRaises(ValidationError):  # credential in the summary
            workflow.transition(change, 'close', self.admin2, outcome='success', closure_summary='pwd=abc123')
        change = workflow.transition(change, 'close', self.admin2, outcome='success', closure_summary='Delivered')
        self.assertEqual(change.status, 'closed')
        self.assertEqual(change.approvals.count(), 1)

    def test_reject_at_every_stage(self):
        ot = ObjectType.objects.get_for_model(Change)
        people = {}
        for role, action in (('executor', 'execute'), ('verifier', 'verify')):
            group = Group.objects.create(name=role)
            people[role] = User.objects.create_user(username=role)
            people[role].groups.add(group)
            perm = ObjectPermission.objects.create(name=role, actions=['view', action])
            perm.object_types.set([ot])
            perm.users.add(people[role])
        config = {**CONFIG, 'netbox_change_workflow': {**CONFIG['netbox_change_workflow'], 'role_groups': {
            'approver': ['Admins'], 'executor': ['Admins', 'executor'], 'verifier': ['Admins', 'verifier']}}}

        def can_reject(change, user):
            return 'reject' in [t.name for t in workflow.available_transitions(change, user)]

        with override_settings(PLUGINS_CONFIG=config):
            for stage in ('requested', 'approved', 'executing', 'verifying'):
                with self.subTest(stage=stage):
                    change = self.make_change(E1='No')
                    workflow.transition(change, 'submit', self.requester)
                    if stage != 'requested':
                        workflow.transition(change, 'approve', self.admin1)
                    if stage in ('executing', 'verifying'):
                        workflow.transition(change, 'start', self.admin1)
                    if stage == 'verifying':
                        workflow.update_checklist_item(change.checklist.get(code='1.1'), self.admin1, 'done')
                        workflow.transition(change, 'to_verification', self.admin1)
                    change.refresh_from_db()
                    self.assertTrue(can_reject(change, self.admin2))  # approvers, always
                    self.assertFalse(can_reject(change, self.requester))
                    self.assertEqual(can_reject(change, people['executor']), stage in ('approved', 'executing'))
                    self.assertEqual(can_reject(change, people['verifier']), stage == 'verifying')
                    with self.assertRaises(ValidationError):  # the reason is required
                        workflow.transition(change, 'reject', self.admin2)
                    approvals = change.approvals.count()
                    who = people['verifier'] if stage == 'verifying' else \
                        people['executor'] if stage != 'requested' else self.admin2
                    change = workflow.transition(change, 'reject', who, comment='Wrong tenant')
                    self.assertEqual(change.status, 'rejected')
                    # an approval decision only at the request; later stages leave it to the journal
                    self.assertEqual(change.approvals.count(), approvals + (stage == 'requested'))
                    self.assertEqual([t.name for t in workflow.available_transitions(change, self.admin2)],
                                     ['reopen'])  # final: only a verifier may reopen it
            # standard changes need no approval: the executor may refuse them at the request
            change = self.make_change(E1='No')
            change.change_type = 'standard'
            change.save()
            workflow.transition(change, 'submit', self.requester)
            change.refresh_from_db()
            self.assertTrue(can_reject(change, people['executor']))
            self.assertFalse(can_reject(change, people['verifier']))

    def test_failed_check_blocks_the_next_phases(self):
        # e.g. the request turns out incomplete at the first check of a standard change;
        # the base items 1.1, 7.1 (executor) and 9.1 (verifier) are all in phase "P"
        ChecklistTemplateItem.objects.create(template=self.template, phase='Q', code='2.1', title='Next phase',
                                             performer='executor', position=10)
        change = self.make_change(E1='Yes', E2='Veeam')
        change.change_type = 'standard'
        change.save()
        workflow.transition(change, 'submit', self.requester)
        workflow.transition(change, 'start_preauthorized', self.admin1)
        workflow.update_checklist_item(change.checklist.get(code='1.1'), self.admin1, 'failed')
        # the same phase goes on, in any order
        workflow.update_checklist_item(change.checklist.get(code='7.1'), self.admin1, 'done')
        with self.assertRaisesMessage(ValidationError, 'next phases are blocked'):
            workflow.update_checklist_item(change.checklist.get(code='2.1'), self.admin1, 'done')
        with self.assertRaises(ValidationError):  # nor can it go to verification
            workflow.transition(change, 'to_verification', self.admin1)
        self.client.force_login(self.admin1)
        page = self.client.get(change.get_absolute_url())
        self.assertContains(page, 'alert-danger')
        self.assertContains(page, 'value="reject"')
        # a mistake can be corrected, and then the work goes on
        workflow.update_checklist_item(change.checklist.get(code='1.1'), self.admin1, 'done')
        workflow.update_checklist_item(change.checklist.get(code='2.1'), self.admin1, 'done')
        # a failure in the last phase blocks nothing before it
        workflow.update_checklist_item(change.checklist.get(code='2.1'), self.admin1, 'failed')
        workflow.update_checklist_item(change.checklist.get(code='1.1'), self.admin1, 'todo')
        change = workflow.transition(change, 'reject', self.admin1, comment='Request incomplete')
        self.assertEqual(change.status, 'rejected')
        self.assertNotContains(self.client.get(change.get_absolute_url()), 'alert-danger')

    def test_reopen(self):
        ot = ObjectType.objects.get_for_model(Change)
        verifier = User.objects.create_user(username='ver')
        verifier.groups.add(Group.objects.create(name='Verifiers'))
        perm = ObjectPermission.objects.create(name='ver', actions=['view', 'verify'])
        perm.object_types.set([ot])
        perm.users.add(verifier)
        root = User.objects.create_user(username='root', is_superuser=True)
        config = {**CONFIG, 'netbox_change_workflow': {**CONFIG['netbox_change_workflow'], 'role_groups': {
            'approver': ['Admins'], 'executor': ['Admins'], 'verifier': ['Verifiers']}}}
        with override_settings(PLUGINS_CONFIG=config):
            # rejected while executing: back to executing
            change = self.make_change(E1='No')
            workflow.transition(change, 'submit', self.requester)
            workflow.transition(change, 'approve', self.admin1)
            workflow.transition(change, 'start', self.admin1)
            change = workflow.transition(change, 'reject', self.admin1, comment='Wrong window')
            self.assertEqual(change.reopen_status, 'executing')
            names = [t.name for t in workflow.available_transitions(change, self.admin1)]
            self.assertNotIn('reopen', names)  # approvers and executors cannot reopen
            self.assertIn('reopen', [t.name for t in workflow.available_transitions(change, verifier)])
            self.assertIn('reopen', [t.name for t in workflow.available_transitions(change, root)])
            with self.assertRaises(ValidationError):  # the reason is required
                workflow.transition(change, 'reopen', verifier)
            change = workflow.transition(change, 'reopen', verifier, comment='Window agreed after all')
            self.assertEqual((change.status, change.reopen_status), ('executing', ''))
            # closed: back to verification, the closure moves to the journal
            workflow.update_checklist_item(change.checklist.get(code='1.1'), self.admin1, 'done')
            workflow.transition(change, 'to_verification', self.admin1)
            workflow.update_checklist_item(change.checklist.get(code='9.1'), verifier, 'done')
            change = workflow.transition(change, 'close', verifier, outcome='success', closure_summary='Delivered')
            change = workflow.transition(change, 'reopen', root, comment='Disk missing')
            self.assertEqual((change.status, change.outcome, change.closure_summary), ('verifying', '', ''))
            self.assertTrue(JournalEntry.objects.filter(assigned_object_id=change.pk,
                                                        comments__contains='Delivered').exists())
            # a final change without the saved status (older records): a safe guess
            change = self.make_change(E1='No')
            workflow.transition(change, 'submit', self.requester)
            change = workflow.transition(change, 'cancel', self.requester, comment='Not needed')
            self.assertEqual(change.reopen_status, 'requested')
            Change.objects.filter(pk=change.pk).update(reopen_status='')
            change.refresh_from_db()
            self.assertEqual(workflow.transition(change, 'reopen', root, comment='Needed').status, 'draft')

    def test_clone(self):
        change = self.make_change(E1='Yes', E2='Veeam', C6=[{'type': 'SSD', 'gb': 80}])
        change.ticket = 'T-1'
        change.save()
        workflow.transition(change, 'submit', self.requester)
        change = workflow.transition(change, 'reject', self.admin1, comment='Missing analysis')
        url = reverse('plugins:netbox_change_workflow:change_add') + f'?clone={change.pk}'
        perm = ObjectPermission.objects.create(name='req-view', actions=['view'])
        perm.object_types.set([ObjectType.objects.get_for_model(ChangeTemplate), ObjectType.objects.get_for_model(Tenant)])
        perm.users.add(self.requester)
        self.client.force_login(self.requester)
        self.assertContains(self.client.get(change.get_absolute_url()), f'?clone={change.pk}')
        form = self.client.get(url)
        self.assertContains(form, 'value="T-1"')
        self.assertContains(form, 'Veeam')
        data = {'template': self.template.pk, 'title': '', 'ticket': 'T-1', 'q_A2': self.tenant.pk,
                'q_B1': 'app – App', 'q_E1': 'Yes', 'q_E2': 'Veeam', 'q_C6-0-type': 'SSD', 'q_C6-0-gb': '80',
                'urgency': 'medium', 'impact': 'medium'}
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302, response.context['form'].errors if response.context else '')
        clone = Change.objects.exclude(pk=change.pk).latest('pk')
        self.assertEqual((clone.status, clone.ticket, clone.answers['E2']), ('draft', 'T-1', 'Veeam'))
        self.assertTrue(JournalEntry.objects.filter(assigned_object_id=clone.pk,
                                                    comments__contains=change.number).exists())

    def test_role_members(self):
        self.assertEqual(set(roles.members(roles.APPROVER)), {self.admin1, self.admin2})
        self.assertFalse(roles.members(roles.REQUESTER).exists())  # no groups: no restriction, no recipients
        self.assertTrue(roles.in_role(self.requester, roles.REQUESTER))
        self.assertFalse(roles.in_role(self.outsider, roles.APPROVER))


@override_settings(PLUGINS_CONFIG=CONFIG)
class BranchGuardTests(WorkflowBase):
    """Merge guard and widget (the branch itself is not provisioned in the test database)."""

    def test_merge_guard(self):
        from types import SimpleNamespace

        from netbox_change_workflow.branching import _merge_guard
        change = self.make_change(E1='No')
        Change.objects.filter(pk=change.pk).update(branch_pk=4242, branch_name='b')
        self.assertFalse(_merge_guard(SimpleNamespace(pk=4242)))
        Change.objects.filter(pk=change.pk).update(status='executing')
        self.assertTrue(_merge_guard(SimpleNamespace(pk=4242)))
        self.assertTrue(_merge_guard(SimpleNamespace(pk=1)))  # a branch not linked to any change

    def test_widget(self):
        from django.test import RequestFactory

        from netbox_change_workflow.widgets import MyChangesWidget
        change = self.make_change(E1='No')
        workflow.transition(change, 'submit', self.requester)
        request = RequestFactory().get('/')
        request.user = self.admin1
        html = MyChangesWidget(config=MyChangesWidget.default_config).render(request)
        self.assertIn(change.number, html)
