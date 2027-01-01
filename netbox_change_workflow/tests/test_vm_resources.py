# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""Changing the resources of an existing VM: VM question, disk columns, row rules, column conditions, apply."""
import contextlib
from types import SimpleNamespace
from unittest import mock

from django.core.exceptions import PermissionDenied, ValidationError
from django.test import TestCase, override_settings

from core.models import ObjectType
from tenancy.models import Tenant
from users.models import ObjectPermission
from virtualization.models import Cluster, ClusterType, VirtualDisk, VirtualMachine

from .pdf_utils import pdf_text
from .test_workflow import CONFIG, WorkflowBase
from netbox_change_workflow import answers, conditions, vm_resources, workflow
from netbox_change_workflow.forms import ChangeForm
from netbox_change_workflow.models import (
    Change,
    ChangeObject,
    ChangeTemplate,
    ChecklistTemplateItem,
    TemplateQuestion,
    parse_object_filter,
)
from netbox_change_workflow.template_import import TemplateImporter, TemplateImportError

DISK_TABLE = {
    'columns': [
        {'name': 'action', 'label': 'Operation', 'type': 'select', 'choices': ['Add', 'Grow', 'Shrink', 'Drop'],
         'required': True},
        {'name': 'disk', 'label': 'Disk', 'type': 'disk', 'source': 'B1', 'required_when': {'action': ['Grow',
                                                                                                     'Shrink', 'Drop']},
         'empty_when': {'action': ['Add']}},
        {'name': 'gb', 'label': 'Size', 'type': 'integer', 'suffix': 'GB', 'empty_when': {'action': ['Drop']}},
        {'name': 'mount', 'label': 'Mount'},
    ],
    'actions': {'Add': 'add', 'Grow': 'extend', 'Shrink': 'shrink', 'Drop': 'remove'},
    'row_label': 'Operation',
}


@override_settings(PLUGINS_CONFIG=CONFIG)
class VMResourcesBase(WorkflowBase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cluster = Cluster.objects.create(name='C1', type=ClusterType.objects.create(name='T', slug='t'))
        cls.other = Tenant.objects.create(name='Other', slug='other')
        cls.vm = VirtualMachine.objects.create(name='vm1', cluster=cluster, tenant=cls.tenant, vcpus=2, memory=4000)
        VirtualDisk.objects.create(virtual_machine=cls.vm, name='Hard disk 1', size=40000)
        VirtualDisk.objects.create(virtual_machine=cls.vm, name='Hard disk 2', size=100000)
        cls.foreign_vm = VirtualMachine.objects.create(name='vm2', cluster=cluster, tenant=cls.other)
        cls.mod = ChangeTemplate.objects.create(name='VM resources', change_type='standard',
                                                title_template='Resources – {B1} – {B2}')
        q = {'template': cls.mod, 'section': 'B'}
        TemplateQuestion.objects.create(code='A2', label='Tenant', type='tenant', required=True, target='tenant',
                                        position=1, **q)
        TemplateQuestion.objects.create(code='B1', label='VM', type='virtual_machine', required=True,
                                        object_filter='tenant_id=A2', target='virtual_machine', position=2, **q)
        TemplateQuestion.objects.create(code='B2', label='Resources', type='multiselect', choices='CPU\nRAM\nDisks',
                                        required=True, position=3, **q)
        TemplateQuestion.objects.create(code='C1', label='vCPU', type='integer', required=True, target='vcpus',
                                        condition='B2 = CPU', position=4, **q)
        TemplateQuestion.objects.create(code='D1', label='RAM', type='integer', required=True, target='memory_gb',
                                        condition='B2 = RAM', position=5, **q)
        TemplateQuestion.objects.create(code='E1', label='Disks', type='table', required=True,
                                        target='virtual_disk_changes', condition='B2 = Disks', table=DISK_TABLE,
                                        position=6, **q)
        TemplateQuestion.objects.create(code='E2', label='Data', type='text', required=True,
                                        condition='E1.action = Drop', position=7, **q)
        for pos, (code, na_when) in enumerate((('3.1', 'B2 ≠ CPU'), ('3.3', 'E1.action ≠ Add'),
                                               ('3.6', 'E1.action ≠ Drop'), ('6.1', ''))):
            ChecklistTemplateItem.objects.create(template=cls.mod, phase='P', code=code, title=code, na_when=na_when,
                                                 performer='verifier' if code == '6.1' else 'executor',
                                                 position=pos)

    def request(self, **raw):
        data = answers.validate(self.mod, {'A2': self.tenant.pk, 'B1': self.vm.pk, **raw})
        change = Change(template=self.mod, requester=self.requester, answers=data, change_type='standard')
        answers.apply_targets(change, data)
        change.save()
        answers.link_answered_objects(change)
        return change


class VMQuestionTests(VMResourcesBase):

    def test_object_filter_syntax(self):
        self.assertEqual(parse_object_filter('tenant_id=A2, site_id = B1'), [('tenant_id', 'A2'), ('site_id', 'B1')])
        self.assertIsNone(parse_object_filter('tenant_id'))
        q = TemplateQuestion(template=self.mod, section='X', code='X1', label='x', type='text',
                             object_filter='tenant_id=A2')
        with self.assertRaises(ValidationError):
            q.full_clean()
        q.code = 'X.1'
        q.object_filter = ''
        with self.assertRaisesMessage(ValidationError, 'starting with a letter'):
            q.full_clean()

    def test_target_needs_matching_type(self):
        for target, type_ in (('virtual_machine', 'text'), ('vcpus', 'text'), ('virtual_disk_changes', 'text')):
            q = TemplateQuestion(template=self.mod, section='X', code='X1', label='x', type=type_, target=target)
            with self.assertRaises(ValidationError, msg=target):
                q.full_clean()
        q = TemplateQuestion(template=self.mod, section='X', code='X1', label='x', type='table',
                             target='virtual_disk_changes', table={'columns': [{'name': 'action'}]})
        with self.assertRaisesMessage(ValidationError, '"actions"'):
            q.full_clean()

    def test_vm_answer_keeps_resources_and_is_linked(self):
        change = self.request(B2=['CPU'], C1=4)
        self.assertEqual(change.answers['B1'], {
            'id': self.vm.pk, 'display': 'vm1',
            'resources': {'vcpus': 2, 'memory': 4000, 'disks': [{'name': 'Hard disk 1', 'size': 40000},
                                                                 {'name': 'Hard disk 2', 'size': 100000}]}})
        self.assertEqual(change.title, 'Resources – vm1 – CPU')
        link = ChangeObject.objects.get(change=change)
        self.assertEqual((link.object_id, link.role), (self.vm.pk, 'involved'))
        self.assertEqual(answers.resources_text(change.answers['B1']['resources']),
                         '2 vCPU · 4 GB RAM · Hard disk 1 40 GB, Hard disk 2 100 GB')

    def test_object_filter_refuses_other_tenant(self):
        with self.assertRaises(ValidationError) as ctx:
            answers.validate(self.mod, {'A2': self.tenant.pk, 'B1': self.foreign_vm.pk, 'B2': ['CPU'], 'C1': 4})
        self.assertIn('B1', ctx.exception.message_dict)

    def test_form_shows_current_resources_and_filter(self):
        form = ChangeForm(initial={'template': self.mod.pk, 'q_A2': self.tenant.pk, 'q_B1': self.vm.pk,
                                   'q_B2': ['Disks']})
        field = form.fields['q_B1']
        self.assertIn('Now: 2 vCPU · 4 GB RAM', field.help_text)
        self.assertEqual(field.widget.attrs.get('hx-get'), '.')  # re-render on a new VM
        self.assertIn('"fieldName":"q_A2","queryParam":"tenant_id"', field.widget.attrs['data-dynamic-params'])
        html = str(form['q_E1'])
        self.assertIn('Hard disk 2 – 100 GB', html)

    def test_form_validates_against_the_vm(self):
        data = {'template': self.mod.pk, 'title': '', 'q_A2': self.tenant.pk, 'q_B1': self.vm.pk,
                'q_B2': ['CPU'], 'q_C1': 2, 'urgency': 'low', 'impact': 'low'}
        form = ChangeForm(data=data)
        self.assertFalse(form.is_valid())
        self.assertIn('already has 2 vCPU', str(form.errors.get('q_C1')))


class DiskTableTests(VMResourcesBase):

    def rows(self, *rows):
        return {'B2': ['Disks'], 'E1': [dict(zip(('action', 'disk', 'gb'), r)) for r in rows]}

    def test_disk_column_and_row_rules(self):
        data = answers.validate(self.mod, {'A2': self.tenant.pk, 'B1': self.vm.pk,
                                           **self.rows(('Add', '', 50), ('Grow', 'Hard disk 2', 200))})
        self.assertEqual(data['E1'][1], {'action': 'Grow', 'disk': 'Hard disk 2', 'gb': 200})
        for bad, text in (
                ((('Grow', 'Hard disk 9', 200),), 'not a valid choice'),      # not a disk of the VM
                ((('Grow', '', 200),), 'is required'),                        # required_when
                ((('Add', 'Hard disk 1', 20),), 'must be left empty'),        # empty_when
                ((('Drop', 'Hard disk 1', 20),), 'must be left empty'),
                ((('Grow', 'Hard disk 2', 50),), 'not larger'),               # against the current size
                ((('Shrink', 'Hard disk 2', 150),), 'not smaller'),
                ((('Add', '', ''),), 'size of the new disk'),
                ((('Grow', 'Hard disk 1', 50), ('Drop', 'Hard disk 1', '')), 'more than one row')):
            with self.assertRaises(ValidationError, msg=bad) as ctx:
                answers.validate(self.mod, {'A2': self.tenant.pk, 'B1': self.vm.pk, 'E2': 'ok', **self.rows(*bad)})
            self.assertIn(text, str(ctx.exception), bad)

    def test_column_conditions(self):
        rows = [{'action': 'Add', 'gb': 5}, {'action': 'Drop', 'disk': 'x'}]
        self.assertTrue(conditions.evaluate('E1.action = Drop', {'E1': rows}))
        self.assertFalse(conditions.evaluate('E1.action ≠ Drop', {'E1': rows}))
        self.assertTrue(conditions.evaluate('E1.action ≠ Grow', {'E1': rows}))
        self.assertTrue(conditions.evaluate('E1.action ≠ Grow', {}))   # hidden table: no row has it
        self.assertFalse(conditions.evaluate('E1.action = Grow', {}))
        self.assertTrue(conditions.evaluate('E1.disk not empty', {'E1': rows}))
        self.assertEqual(conditions.referenced_code('E1.action = Drop'), 'E1')

    def test_question_shown_and_items_na_from_columns(self):
        with self.assertRaises(ValidationError) as ctx:  # E2 is shown (and required) because a disk is dropped
            answers.validate(self.mod, {'A2': self.tenant.pk, 'B1': self.vm.pk,
                                        **self.rows(('Drop', 'Hard disk 2', ''))})
        self.assertIn('E2', ctx.exception.message_dict)
        change = self.request(E2='no data', **self.rows(('Drop', 'Hard disk 2', '')))
        status = dict(change.checklist.values_list('code', 'status'))
        self.assertEqual((status['3.1'], status['3.3'], status['3.6']), ('na', 'na', 'todo'))

    def test_summary(self):
        change = self.request(B2=['CPU', 'RAM', 'Disks'], C1=4, D1=8, E2='ok',
                              E1=[{'action': 'Add', 'gb': 50, 'mount': '/data'},
                                  {'action': 'Grow', 'disk': 'Hard disk 2', 'gb': 200},
                                  {'action': 'Drop', 'disk': 'Hard disk 1'}])
        self.assertEqual(vm_resources.summary(change)['lines'], [
            'vCPU: 2 → 4', 'Memory: 4 → 8 GB', 'New disk: 50 GB (/data)', 'Hard disk 2: 100 → 200 GB',
            'Remove Hard disk 1 (40 GB)'])


@override_settings(PLUGINS_CONFIG=CONFIG)
class ApplyTests(VMResourcesBase):
    """The logic of "Apply in the branch", run against main (no branch is provisioned in tests)."""

    def setUp(self):
        perm = ObjectPermission.objects.create(name='vm', actions=['view', 'add', 'change', 'delete'])
        perm.object_types.set([ObjectType.objects.get_for_model(VirtualMachine),
                               ObjectType.objects.get_for_model(VirtualDisk)])
        perm.users.add(self.admin1)
        branch = SimpleNamespace(name='b', connection_name='default')
        patches = (
            mock.patch.object(vm_resources, 'check_allowed', return_value=branch),
            mock.patch.object(vm_resources.branching, 'activate_branch', lambda b: contextlib.nullcontext()),
            mock.patch.object(vm_resources, '_created_by_change', side_effect=self.created_in_branch),
        )
        self.added = 0
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def created_in_branch(self, change, branch, vm):
        return self.added

    def test_apply_and_repeat(self):
        change = self.request(B2=['CPU', 'RAM', 'Disks'], C1=4, D1=8, E2='ok',
                              E1=[{'action': 'Add', 'gb': 50, 'mount': '/data'},
                                  {'action': 'Grow', 'disk': 'Hard disk 2', 'gb': 200},
                                  {'action': 'Drop', 'disk': 'Hard disk 1'}])
        done = vm_resources.apply(change, self.admin1)
        self.assertEqual(len(done), 5, done)
        self.vm.refresh_from_db()
        self.assertEqual((self.vm.vcpus, self.vm.memory), (4, 8000))
        self.assertEqual(dict(self.vm.virtualdisks.values_list('name', 'size')),
                         {'Hard disk 2': 200000, 'Hard disk 3': 50000})
        self.added = 1  # the disk added above, as the branch's change log reports it
        self.assertEqual(vm_resources.apply(change, self.admin1), [])
        self.assertIn('Resources applied', change.journal_entries.first().comments)

    def test_apply_needs_object_permissions(self):
        change = self.request(B2=['Disks'], E2='ok', E1=[{'action': 'Drop', 'disk': 'Hard disk 1'}])
        with self.assertRaisesMessage(ValidationError, 'not found'):  # cannot even see the VM
            vm_resources.apply(change, self.admin2)
        perm = ObjectPermission.objects.create(name='vm-view', actions=['view'])
        perm.object_types.set([ObjectType.objects.get_for_model(VirtualMachine),
                               ObjectType.objects.get_for_model(VirtualDisk)])
        perm.users.add(self.admin2)
        admin2 = type(self.admin2).objects.get(pk=self.admin2.pk)  # without the cached permissions
        with self.assertRaises(PermissionDenied):
            vm_resources.apply(change, admin2)
        self.assertTrue(self.vm.virtualdisks.filter(name='Hard disk 1').exists())

    def test_merge_upgrades_involved_link(self):
        change = self.request(B2=['CPU'], C1=4)
        branch = mock.Mock()
        branch.name = 'b'
        from core.choices import ObjectChangeActionChoices as A
        oc = SimpleNamespace(changed_object_type=ObjectType.objects.get_for_model(VirtualMachine),
                             changed_object_id=self.vm.pk, action=A.ACTION_UPDATE, object_repr='vm1')
        branch.get_merged_changes.return_value.select_related.return_value.order_by.return_value = [oc]
        workflow.link_branch_objects(change, branch, self.admin1)
        self.assertEqual(ChangeObject.objects.get(change=change).role, 'modified')


class TemplateFileTests(TestCase):

    def test_import_resources_template(self):
        spec = {'name': 'VM resources', 'change_type': 'standard', 'questions': [
            {'code': 'B1', 'section': 'B', 'label': 'VM', 'type': 'virtual_machine', 'target': 'virtual_machine',
             'object_filter': 'tenant_id=A2'},
            {'code': 'E1', 'section': 'E', 'label': 'Disks', 'type': 'table', 'target': 'virtual_disk_changes',
             'table': DISK_TABLE}], 'items': []}
        TemplateImporter().run(spec)
        self.assertEqual(TemplateQuestion.objects.get(code='B1').object_filter, 'tenant_id=A2')
        bad = {**spec, 'questions': [{**spec['questions'][0], 'type': 'text'}]}
        with self.assertRaisesMessage(TemplateImportError, 'Question B1: object_filter: Only NetBox object questions'):
            TemplateImporter().run(bad)
        with self.assertRaisesMessage(TemplateImportError, 'Template "VM resources": description:'):
            TemplateImporter().run({**spec, 'description': 'x' * 201})


@override_settings(PLUGINS_CONFIG=CONFIG, LOGIN_REQUIRED=True)
class ResourcesPanelTests(VMResourcesBase):

    def test_change_page_and_print(self):
        change = self.request(B2=['CPU'], C1=4)
        self.client.force_login(self.admin1)
        page = self.client.get(change.get_absolute_url()).content.decode()
        self.assertIn('vCPU: 2 → 4', page)
        self.assertIn('at the request: 2 vCPU', page)
        printed = pdf_text(self.client.get(change.get_absolute_url() + 'print/').content)
        self.assertIn('at the request: 2 vCPU', printed)
        # applying is refused until the change is executing (no button, a reason instead)
        response = self.client.post(change.get_absolute_url() + 'resources/', follow=True)
        self.assertEqual(response.status_code, 200)
        self.assertFalse(self.vm.virtualdisks.filter(size__gt=100000).exists())


class ExampleFileTests(TestCase):

    def test_example_imports(self):
        """examples/vm-resources.json, when the repository is available (not in an installed package)."""
        import json
        from pathlib import Path
        path = Path(__file__).resolve().parents[2] / 'examples' / 'vm-resources.json'
        if not path.exists():
            self.skipTest('repository examples not available')
        TemplateImporter().run(json.loads(path.read_text()), dry_run=True)
