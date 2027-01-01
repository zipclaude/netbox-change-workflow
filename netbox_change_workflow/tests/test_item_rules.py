# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""Requirement, binding and dependencies of checklist items; work done in stages (suspension, more branches)."""
import datetime
from types import SimpleNamespace
from unittest import mock

from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse

from .test_workflow import CONFIG, WorkflowBase
from netbox_change_workflow import vm_resources, workflow
from netbox_change_workflow.branching import _merge_guard, change_of_branch
from netbox_change_workflow.forms import ExecutionDataForm
from netbox_change_workflow.models import Change, ChecklistTemplateItem, TemplateQuestion
from netbox_change_workflow.template_import import TemplateImporter, TemplateImportError

ITEMS = (
    ('3.1', {'binding': 'hard', 'depends_on': 'X1'}),
    ('3.2', {'binding': 'soft'}),
    ('3.3', {}),
    ('3.4', {'requirement': 'optional'}),
    ('3.5', {'binding': 'deferrable', 'na_when': 'E1 = No'}),
    ('3.6', {'binding': 'deferrable', 'depends_on': '3.5'}),
    ('3.7', {'requirement': 'disabled', 'binding': 'hard'}),
    ('3.8', {'depends_on': '3.7'}),
)


@override_settings(PLUGINS_CONFIG=CONFIG)
class ItemRulesTests(WorkflowBase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        cls.template.items.filter(performer='executor').delete()
        TemplateQuestion.objects.create(template=cls.template, section='X', code='X1', label='Suitable', type='select',
                                        choices='Yes\nNo', required=True, filled_by='executor', position=90)
        TemplateQuestion.objects.create(template=cls.template, section='X', code='X2', label='Job', type='text',
                                        required=True, filled_by='executor', position=91)
        for pos, (code, rules) in enumerate(ITEMS, start=1):
            item = ChecklistTemplateItem(template=cls.template, phase='3', code=code, title=f'Step {code}',
                                         performer='executor', position=pos, **rules)
            item.full_clean()
            item.save()

    def executing(self, **raw):
        change = self.make_change(**(raw or {'E1': 'Yes', 'E2': 'Veeam'}))
        workflow.transition(change, 'submit', self.requester)
        workflow.transition(change, 'approve', self.admin1)
        return workflow.transition(change, 'start', self.admin1)

    def set(self, change, code, status='done', **kwargs):
        return workflow.update_checklist_item(change.checklist.get(code=code), self.admin1, status, **kwargs)

    def answer(self, change, **data):
        change.refresh_from_db()
        form = ExecutionDataForm(instance=change, data={f'q_{k}': v for k, v in data.items()})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        change.refresh_from_db()

    def test_locks(self):
        change = self.executing()
        self.assertFalse(change.checklist.filter(code='3.7').exists())  # disabled: not copied
        with self.assertRaisesMessage(ValidationError, 'To complete first: X1 Suitable'):
            self.set(change, '3.1')
        self.answer(change, X1='No')  # partial: X2 is required, but only before the verification
        with self.assertRaisesMessage(ValidationError, '3.1 Step 3.1'):
            self.set(change, '3.3')
        with self.assertRaisesMessage(ValidationError, 'cannot be marked as not applicable'):
            self.set(change, '3.1', 'na', na_reason='no')
        self.set(change, '3.1', 'failed')  # failed is still open: it keeps its lock
        with self.assertRaises(ValidationError):
            self.set(change, '3.3')
        self.set(change, '3.1')
        with self.assertRaisesMessage(ValidationError, '3.2 Step 3.2'):
            self.set(change, '3.3')
        self.set(change, '3.2', 'na', na_reason='No data on the VM')  # skipped, with the reason
        self.set(change, '3.3')
        self.set(change, '3.8')  # depends on a disabled item: ignored
        with self.assertRaisesMessage(ValidationError, 'cannot be deferred'):
            self.set(change, '3.3', 'deferred', na_reason='later')

    def test_stages(self):
        change = self.executing()
        self.answer(change, X1='Yes')
        for code in ('3.1', '3.2', '3.3', '3.8'):
            self.set(change, code)
        with self.assertRaisesMessage(ValidationError, 'A reason is required to defer'):
            self.set(change, '3.5', 'deferred')
        item = self.set(change, '3.5', 'deferred', na_reason='In production in two weeks',
                        deferred_until=datetime.date(2027, 1, 15))
        self.assertEqual((item.status, item.deferred_until), ('deferred', datetime.date(2027, 1, 15)))
        with self.assertRaises(ValidationError):
            self.set(change, '3.6')  # its dependency is deferred...
        self.set(change, '3.6', 'deferred', na_reason='After the backup')  # ...so it can only be deferred too

        # what is done can be merged, while executing and while suspended
        Change.objects.filter(pk=change.pk).update(branch_pk=4242, branch_name='b')
        change.refresh_from_db()
        self.assertTrue(_merge_guard(SimpleNamespace(pk=4242)))
        with self.assertRaises(ValidationError):  # the reason is required
            workflow.transition(change, 'suspend', self.admin1)
        change = workflow.transition(change, 'suspend', self.admin1, comment='Waiting for the go-live')
        self.assertEqual(change.status, 'suspended')
        self.assertTrue(_merge_guard(SimpleNamespace(pk=4242)))
        self.client.force_login(self.admin1)
        self.assertContains(self.client.get(change.get_absolute_url()), '2027-01-15')
        for mode in ('full', 'worksheet'):
            url = reverse('plugins:netbox_change_workflow:change_print', args=[change.pk])
            self.assertEqual(self.client.get(f'{url}?mode={mode}').status_code, 200)

        change = workflow.transition(change, 'resume', self.admin1)
        Change.objects.filter(pk=change.pk).update(branch_pk=None)
        self.answer(change, X1='Yes', X2='Job 1')
        with self.assertRaisesMessage(ValidationError, '3.5 Step 3.5; 3.6 Step 3.6'):
            workflow.transition(change, 'to_verification', self.admin1)
        self.assertIsNone(self.set(change, '3.5').deferred_until)
        self.set(change, '3.6')
        # 3.4 is optional and was never touched
        self.assertEqual(workflow.transition(change, 'to_verification', self.admin1).status, 'verifying')

    def test_deferrable_failure_stops_nothing(self):
        ChecklistTemplateItem.objects.create(template=self.template, phase='4', code='4.1', title='Next',
                                             performer='executor', position=50)
        change = self.executing()
        self.answer(change, X1='Yes')
        for code in ('3.1', '3.2'):
            self.set(change, code)
        self.set(change, '3.5', 'failed')
        self.set(change, '4.1')
        self.set(change, '3.3', 'failed')
        with self.assertRaisesMessage(ValidationError, 'next phases are blocked'):
            self.set(change, '4.1')

    def test_automatic_na_of_a_deferred_item(self):
        change = self.executing()
        self.set(change, '3.5', 'deferred', na_reason='later')
        change.refresh_from_db()
        change.answers['E1'] = 'No'
        change.save()
        self.assertEqual(change.checklist.get(code='3.5').status, 'na')

    def test_page_refreshes_the_unlocked_items(self):
        change = self.executing()
        self.answer(change, X1='Yes')
        self.client.force_login(self.admin1)
        self.assertContains(self.client.get(change.get_absolute_url()), 'To complete first')
        item, following = (change.checklist.get(code=c) for c in ('3.1', '3.3'))
        url = reverse('plugins:netbox_change_workflow:checklistitem_update', args=[item.pk])
        response = self.client.post(url, {'status': 'done', 'deferred_until': ''}, HTTP_HX_REQUEST='true')
        self.assertContains(response, f'id="checklist-item-{following.pk}" hx-swap-oob="true"')
        optional = change.checklist.get(code='3.5')
        url = reverse('plugins:netbox_change_workflow:checklistitem_update', args=[optional.pk])
        for date, status in (('not a date', 'todo'), ('2027-01-15', 'deferred')):
            response = self.client.post(url, {'status': 'deferred', 'na_reason': 'later', 'deferred_until': date},
                                        HTTP_HX_REQUEST='true')
            self.assertEqual(response.status_code, 200)
            optional.refresh_from_db()
            self.assertEqual(optional.status, status)

    def test_template_rules(self):
        base = {'template': self.template, 'phase': 'P', 'code': '5.1', 'title': 'x', 'position': 60}
        for wrong in ({'requirement': 'optional', 'binding': 'hard'}, {'depends_on': '5.1'}, {'depends_on': '9.9'}):
            with self.subTest(wrong), self.assertRaises(ValidationError):
                ChecklistTemplateItem(**base, **wrong).full_clean()
        ChecklistTemplateItem(**base, depends_on='3.1, X1').full_clean()
        spec = {'name': 'Staged', 'questions': [{'code': 'X1', 'section': 'X', 'label': 'x', 'type': 'text'}],
                'items': [{'code': '1', 'phase': 'P', 'title': 'a', 'binding': 'hard', 'depends_on': 'X1'},
                          {'code': '2', 'phase': 'P', 'title': 'b', 'binding': 'deferrable', 'depends_on': '1'}]}
        template = TemplateImporter().run(spec)
        self.assertEqual(template.items.get(code='2').binding, 'deferrable')
        spec['items'][0]['depends_on'] = '2'
        with self.assertRaisesMessage(TemplateImportError, 'not an earlier item'):
            TemplateImporter().run(spec)
        spec['items'][0].update(depends_on='', binding='strong')
        with self.assertRaisesMessage(TemplateImportError, 'invalid binding'):
            TemplateImporter().run(spec)

    def test_further_branch(self):
        change = self.executing()
        Change.objects.filter(pk=change.pk).update(branch_pk=4242, branch_name='chg-1')
        merged = SimpleNamespace(pk=4242, name='chg-1', status='merged')
        new = SimpleNamespace(pk=4343, name='chg-2', status='ready')
        with mock.patch.object(workflow, 'get_branch', side_effect={4242: merged, 4343: new}.get):
            change = workflow.set_branch(change, self.admin1, 'link', new)
            self.assertEqual((change.branch_pk, change.merged_branches), (4343, [{'id': 4242, 'name': 'chg-1'}]))
            with self.assertRaisesMessage(ValidationError, 'already has a branch'):
                workflow.set_branch(change, self.admin1, 'link', SimpleNamespace(pk=1, name='x', status='ready'))
        self.assertEqual(change_of_branch(4242), change)
        self.assertEqual(change_of_branch(4343), change)
        self.assertEqual(workflow.branch_slug(change, 2)[:13], f'chg-{change.pk:06d}-2-')


class ExtendByTests(WorkflowBase):
    def test_additional_space(self):
        columns = [{'name': n, 'type': t} for n, t in (('action', 'text'), ('disk', 'text'), ('gb', 'integer'))]
        question = TemplateQuestion(template=self.template, section='D', code='D1', label='Disks', type='table',
                                    target='virtual_disk_changes',
                                    table={'columns': columns, 'actions': {'Extend': 'extend'}, 'extend_by': True})
        row = {'D1': [{'action': 'Extend', 'disk': 'Hard disk 1', 'gb': 20}]}
        sizes = {'Hard disk 1': 100000}
        self.assertEqual(vm_resources._disk_errors(question, row, sizes), [])
        question.table['extend_by'] = False  # then 20 GB is the new size: smaller than now
        self.assertEqual(len(vm_resources._disk_errors(question, row, sizes)), 1)
