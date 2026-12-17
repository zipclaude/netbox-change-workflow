# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""Questions answered by the executor (execution data)."""
from django.core.exceptions import ValidationError
from django.test import override_settings
from django.urls import reverse

from .pdf_utils import pdf_fields, pdf_text
from .test_workflow import CONFIG, WorkflowBase
from netbox_change_workflow import answers, workflow
from netbox_change_workflow.forms import ChangeForm, ExecutionDataForm
from netbox_change_workflow.models import Change, ChecklistTemplateItem, TemplateQuestion
from netbox_change_workflow.template_import import TemplateImporter, TemplateImportError

URL = 'plugins:netbox_change_workflow:change_execution'


@override_settings(PLUGINS_CONFIG=CONFIG)
class ExecutionDataTests(WorkflowBase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        q = {'template': cls.template, 'section': 'X', 'filled_by': 'executor'}
        TemplateQuestion.objects.create(code='X1', label='Backup product', type='select', choices='Veeam\nOther',
                                        required=True, condition='E1 = Yes', position=10, **q)
        TemplateQuestion.objects.create(code='X2', label='Platform', type='text', required=True, position=11, **q)
        TemplateQuestion.objects.create(code='X3', label='Notes', type='longtext', position=12, **q)
        ChecklistTemplateItem.objects.create(template=cls.template, phase='P', code='7.2', title='Backup copy',
                                             performer='executor', na_when='X1 = Other', position=5)

    def executing(self, **raw):
        change = self.make_change(**raw)
        workflow.transition(change, 'submit', self.requester)
        workflow.transition(change, 'approve', self.admin1)
        return workflow.transition(change, 'start', self.admin1)

    def test_pdf_layouts(self):
        TemplateQuestion.objects.create(template=self.template, section='X', filled_by='executor', code='X4',
                                        label='VMware tools', type='text', condition='X2 = VMware', position=13)
        change = self.executing(E1='Yes', E2='Veeam')
        url = reverse('plugins:netbox_change_workflow:change_print', args=[change.pk])
        self.client.force_login(self.admin1)
        response = self.client.get(url)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn(f'{change.number.lower()}-full.pdf', response['Content-Disposition'])
        full = pdf_text(response.content)
        self.assertIn('Journal', full)
        self.assertIn('status when printed: Executing', full)
        self.assertNotIn('Signatures', full)
        self.assertFalse(pdf_fields(response.content))  # the record is not a form

        request = pdf_text(self.client.get(url + '?mode=request').content)
        for text in ('Request and approval', 'Signatures', 'Approvals', 'Objects'):
            self.assertIn(text, request)
        for text in ('Journal', 'Checklist', 'Execution data'):
            self.assertNotIn(text, request)

        content = self.client.get(url + '?mode=worksheet').content
        sheet, fields = pdf_text(content), pdf_fields(content)
        self.assertIn('Signatures', sheet)
        self.assertNotIn('Journal', sheet)
        # X1 shown (E1 = Yes); X4 depends on an answer the paper will give
        self.assertTrue({'q.X1', 'q.X2', 'q.X3', 'q.X4', 'item.1_1.outcome', 'item.1_1.evidence', 'item.1_1.by'}
                        <= set(fields))
        self.assertIn('Only if X2 = VMware', sheet)
        self.assertEqual(self.client.get(url + '?mode=bogus')['Content-Disposition'].count('-full.pdf'), 1)

        # recorded answers and items are printed, not asked again, and settle the conditions on them
        change.answers = {**change.answers, 'X2': 'Hyper-V'}
        change.save()
        workflow.update_checklist_item(change.checklist.get(code='1.1'), self.admin1, 'done', evidence='ok-1')
        content = self.client.get(url + '?mode=worksheet').content
        sheet, fields = pdf_text(content), pdf_fields(content)
        self.assertIn('Hyper-V', sheet)
        self.assertIn('ok-1', sheet)
        self.assertFalse({'q.X2', 'q.X4', 'item.1_1.outcome'} & set(fields))
        # questions hidden by the request answers are left out
        other = self.executing(E1='No')
        content = self.client.get(reverse('plugins:netbox_change_workflow:change_print', args=[other.pk]) +
                                  '?mode=worksheet').content
        self.assertNotIn('q.X1', pdf_fields(content))
        self.assertNotIn('Backup product', pdf_text(content))

    def test_request_form_shows_only_requester_questions(self):
        form = ChangeForm(instance=self.make_change(E1='Yes', E2='Veeam'))
        self.assertIn('q_E2', form.fields)
        self.assertFalse({'q_X1', 'q_X2', 'q_X3'} & set(form.fields))

    def test_execution_form_conditions_and_merge(self):
        change = self.executing(E1='Yes', E2='Veeam')
        form = ExecutionDataForm(instance=change)
        self.assertEqual(list(form.fields), ['q_X1', 'q_X2', 'q_X3'])
        form = ExecutionDataForm(instance=change, data={'q_X1': 'Veeam', 'q_X2': 'VMware', 'q_X3': ''})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        change.refresh_from_db()
        self.assertEqual((change.answers['E2'], change.answers['X1'], change.answers['X2']),
                         ('Veeam', 'Veeam', 'VMware'))
        self.assertNotIn('X3', change.answers)
        # without backup, the backup product is not asked
        self.assertNotIn('q_X1', ExecutionDataForm(instance=self.executing(E1='No')).fields)
        # credentials are refused here too
        form = ExecutionDataForm(instance=change, data={'q_X1': 'Veeam', 'q_X2': 'VMware', 'q_X3': 'password=abc12'})
        self.assertFalse(form.is_valid())
        self.assertIn('q_X3', form.errors)

    def test_verification_needs_required_execution_data(self):
        change = self.executing(E1='Yes', E2='Veeam')
        for code in ('1.1', '7.1', '7.2'):
            workflow.update_checklist_item(change.checklist.get(code=code), self.admin1, 'done')
        with self.assertRaisesMessage(ValidationError, 'X1 Backup product; X2 Platform'):
            workflow.transition(change, 'to_verification', self.admin1)
        form = ExecutionDataForm(instance=change, data={'q_X1': 'Veeam', 'q_X2': 'VMware'})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        change = workflow.transition(change, 'to_verification', self.admin1)
        self.assertEqual(change.status, 'verifying')

    def test_auto_na_from_execution_data(self):
        change = self.executing(E1='Yes', E2='Veeam')
        form = ExecutionDataForm(instance=change, data={'q_X1': 'Other', 'q_X2': 'VMware'})
        self.assertTrue(form.is_valid(), form.errors)
        form.save()
        self.assertEqual(change.checklist.get(code='7.2').status, 'na')

    def test_request_answers_keep_execution_data(self):
        base = {'A2': self.tenant.pk, 'B1': 'app – App', 'E1': 'No'}
        with self.assertRaises(ValidationError) as cm:
            answers.validate(self.template, {**base, 'X2': 'VMware'})
        self.assertIn('X2', cm.exception.message_dict)
        data = answers.validate(self.template, base, stored={'E1': 'Yes', 'X2': 'VMware'})
        self.assertEqual(data['X2'], 'VMware')
        self.assertEqual(data['E1'], 'No')
        data = answers.validate(self.template, {'X2': 'Proxmox'}, stored=data, filled_by='executor')
        self.assertEqual((data['X2'], data['E1']), ('Proxmox', 'No'))

    def test_question_rules(self):
        with self.assertRaises(ValidationError):
            TemplateQuestion(template=self.template, section='X', code='X9', label='x', type='text',
                             filled_by='executor', target='ticket').full_clean()
        with self.assertRaises(ValidationError):
            TemplateQuestion(template=self.template, section='A', code='A9', label='x', type='text',
                             condition='X2 = VMware').full_clean()
        spec = {'name': 'T', 'items': [], 'questions': [
            {'code': 'X1', 'section': 'X', 'label': 'x', 'type': 'text', 'filled_by': 'executor'},
            {'code': 'A1', 'section': 'A', 'label': 'a', 'type': 'text', 'condition': 'X1 = y'}]}
        with self.assertRaisesMessage(TemplateImportError, 'cannot depend on an executor question'):
            TemplateImporter().validate(spec)
        spec['questions'] = [{'code': 'X1', 'section': 'X', 'label': 'x', 'type': 'text', 'filled_by': 'executor',
                              'target': 'ticket'}]
        with self.assertRaisesMessage(TemplateImportError, 'cannot have a target'):
            TemplateImporter().validate(spec)
        spec['questions'] = [{'code': 'X1', 'section': 'X', 'label': 'x', 'type': 'text', 'filled_by': 'nobody'}]
        with self.assertRaisesMessage(TemplateImportError, 'invalid filled_by'):
            TemplateImporter().validate(spec)

    def test_view(self):
        draft = self.make_change(E1='No')
        self.client.force_login(self.admin1)
        self.assertEqual(self.client.get(reverse(URL, args=[draft.pk])).status_code, 403)
        change = self.executing(E1='No')
        page = self.client.get(change.get_absolute_url())
        self.assertContains(page, reverse(URL, args=[change.pk]))
        self.assertContains(page, 'X2')  # missing required answer announced
        response = self.client.get(reverse(URL, args=[change.pk]))
        self.assertContains(response, 'name="q_X2"')
        self.assertNotContains(response, 'name="q_X1"')
        response = self.client.post(reverse(URL, args=[change.pk]), {'q_X2': 'VMware', '_update': ''})
        self.assertRedirects(response, change.get_absolute_url(), fetch_redirect_response=False)
        self.assertEqual(Change.objects.get(pk=change.pk).answers['X2'], 'VMware')
        self.assertIn('VMware', pdf_text(self.client.get(reverse('plugins:netbox_change_workflow:change_print',
                                                                 args=[change.pk])).content))
        # whoever may not execute cannot record execution data
        self.client.force_login(self.requester)
        self.assertEqual(self.client.get(reverse(URL, args=[change.pk])).status_code, 403)
