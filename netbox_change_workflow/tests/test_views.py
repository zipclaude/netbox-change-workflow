# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""UI views of the configuration models, with NetBox's standard view test cases."""
import json
import unittest
from pathlib import Path

from django.test import override_settings
from django.urls import reverse

from users.models import ObjectPermission
from utilities.testing import TestCase, ViewTestCases

from netbox_change_workflow.models import ChangeTemplate, ChoiceList, ChoiceListItem, EvidenceValidator

# Repository example; absent when the package is installed normally (e.g. in CI), then its test is skipped
EXAMPLE = Path(__file__).resolve().parents[2] / 'examples' / 'new-vm.json'
SPEC = {
    'name': 'Firewall rule',
    'change_type': 'standard',
    'title_template': 'Firewall rule – {A1}',
    'lists': [{'name': 'Protocols', 'values': ['TCP', 'UDP', {'value': 'ICMP', 'comment': 'ping only'}]}],
    'questions': [
        {'code': 'A1', 'section': 'A. Rule', 'label': 'Purpose', 'type': 'text', 'required': True},
        {'code': 'A2', 'section': 'A. Rule', 'label': 'Protocol', 'type': 'select', 'list': 'Protocols'},
    ],
    'items': [
        {'code': '1.1', 'phase': '1. Apply', 'title': 'Add the rule', 'performer': 'executor'},
        {'code': '2.1', 'phase': '2. Verify', 'title': 'Test the flow', 'performer': 'verifier',
         'evidence_required': True},
    ],
}


class PluginURLMixin:
    def _get_base_url(self):
        return f'plugins:{self.model._meta.app_label}:{self.model._meta.model_name}_{{}}'


class ChangeTemplateViewTest(
    PluginURLMixin,
    ViewTestCases.BulkImportObjectsViewTestCase,
    ViewTestCases.BulkEditObjectsViewTestCase,
    ViewTestCases.BulkDeleteObjectsViewTestCase,
    ViewTestCases.GetObjectViewTestCase,
    ViewTestCases.GetObjectChangelogViewTestCase,
    ViewTestCases.CreateObjectViewTestCase,
    ViewTestCases.EditObjectViewTestCase,
    ViewTestCases.DeleteObjectViewTestCase,
    ViewTestCases.ListObjectsViewTestCase,
):
    model = ChangeTemplate

    @classmethod
    def setUpTestData(cls):
        templates = ChangeTemplate.objects.bulk_create(
            [ChangeTemplate(name=f'Template {i}', change_type='normal') for i in range(1, 4)]
        )
        cls.csv_update_data = ('id,description', *(f'{t.pk},Updated {t.pk}' for t in templates))
        cls.form_data = {
            'name': 'Template X',
            'change_type': 'standard',
            'description': 'A standard change',
            'title_template': '',
            'is_active': True,
        }
        cls.csv_data = (
            'name,change_type,description',
            'Imported 1,normal,First',
            'Imported 2,standard,Second',
            'Imported 3,emergency,Third',
        )
        cls.bulk_edit_data = {'description': 'Bulk edited', 'change_type': 'standard'}


class ChoiceListViewTest(
    PluginURLMixin,
    ViewTestCases.BulkImportObjectsViewTestCase,
    ViewTestCases.BulkEditObjectsViewTestCase,
    ViewTestCases.BulkDeleteObjectsViewTestCase,
    ViewTestCases.GetObjectViewTestCase,
    ViewTestCases.GetObjectChangelogViewTestCase,
    ViewTestCases.CreateObjectViewTestCase,
    ViewTestCases.EditObjectViewTestCase,
    ViewTestCases.DeleteObjectViewTestCase,
    ViewTestCases.ListObjectsViewTestCase,
):
    model = ChoiceList

    @classmethod
    def setUpTestData(cls):
        lists = ChoiceList.objects.bulk_create([ChoiceList(name=f'List {i}') for i in range(1, 4)])
        cls.csv_update_data = ('id,description', *(f'{c.pk},Updated {c.pk}' for c in lists))
        cls.form_data = {'name': 'List X', 'description': 'Another list'}
        cls.csv_data = (
            'name,description',
            'Imported 1,First',
            'Imported 2,Second',
            'Imported 3,Third',
        )
        cls.bulk_edit_data = {'description': 'Bulk edited'}


class EvidenceValidatorViewTest(
    PluginURLMixin,
    ViewTestCases.BulkImportObjectsViewTestCase,
    ViewTestCases.BulkEditObjectsViewTestCase,
    ViewTestCases.BulkDeleteObjectsViewTestCase,
    ViewTestCases.GetObjectViewTestCase,
    ViewTestCases.GetObjectChangelogViewTestCase,
    ViewTestCases.CreateObjectViewTestCase,
    ViewTestCases.EditObjectViewTestCase,
    ViewTestCases.DeleteObjectViewTestCase,
    ViewTestCases.ListObjectsViewTestCase,
):
    model = EvidenceValidator

    @classmethod
    def setUpTestData(cls):
        items = EvidenceValidator.objects.bulk_create([EvidenceValidator(name=f'v{i}', pattern='.*') for i in range(1, 4)])
        cls.csv_update_data = ('id,description', *(f'{v.pk},Updated {v.pk}' for v in items))
        cls.form_data = {'name': 'vlan', 'pattern': r'lan-\d{2}', 'message': 'Bad VLAN', 'examples': 'lan-01\nlan-99'}
        cls.csv_data = (
            'name,pattern',
            'i1,a+',
            'i2,b+',
            'i3,c+',
        )
        cls.bulk_edit_data = {'description': 'Bulk edited'}


class ChoiceListItemViewTest(
    PluginURLMixin,
    ViewTestCases.BulkImportObjectsViewTestCase,
    ViewTestCases.BulkEditObjectsViewTestCase,
    ViewTestCases.BulkDeleteObjectsViewTestCase,
):
    # No ListObjectsViewTestCase: a value has no page of its own (it links to its list), which the standard
    # list test requires; the list page is covered by test_buttons.
    model = ChoiceListItem

    @classmethod
    def setUpTestData(cls):
        colours = ChoiceList.objects.create(name='Colours')
        ChoiceList.objects.create(name='Sizes')
        items = ChoiceListItem.objects.bulk_create(
            [ChoiceListItem(choice_list=colours, value=v) for v in ('Red', 'Green', 'Blue')]
        )
        cls.csv_update_data = ('id,comment', *(f'{i.pk},Updated {i.pk}' for i in items))
        cls.csv_data = (
            'choice_list,value,comment',
            'Sizes,Small,',
            'Sizes,Medium,',
            'Sizes,Large,XL included',
        )
        cls.bulk_edit_data = {'comment': 'Bulk edited', 'is_active': False}


@override_settings(EXEMPT_VIEW_PERMISSIONS=['*'])
class TemplateFileImportViewTest(TestCase):
    url = 'plugins:netbox_change_workflow:changetemplate_import_file'
    MODELS = ('changetemplate', 'checklisttemplateitem', 'templatequestion', 'choicelist', 'choicelistitem')

    def grant(self, *extra):
        permission = ObjectPermission.objects.create(name='Import templates', actions=['add', 'change'])
        permission.users.add(self.user)
        from core.models import ObjectType
        permission.object_types.set(
            [ObjectType.objects.get(app_label='netbox_change_workflow', model=m) for m in self.MODELS + extra]
        )

    def test_permission_required(self):
        self.assertHttpStatus(self.client.get(reverse(self.url)), 403)

    def test_dry_run_saves_nothing(self):
        self.grant()
        response = self.client.post(reverse(self.url), {'data': json.dumps(SPEC), 'dry_run': 'on'})
        self.assertHttpStatus(response, 200)
        self.assertContains(response, 'Dry run')
        self.assertFalse(ChangeTemplate.objects.exists())

    def test_import(self):
        self.grant()
        response = self.client.post(reverse(self.url), {'data': json.dumps(SPEC)})
        template = ChangeTemplate.objects.get(name=SPEC['name'])
        self.assertRedirects(response, template.get_absolute_url(), fetch_redirect_response=False)
        self.assertEqual(template.questions.count(), 2)
        self.assertEqual(template.items.count(), 2)
        self.assertEqual(ChoiceList.objects.get(name='Protocols').items.count(), 3)

    def test_validators_need_their_permission(self):
        self.grant()
        spec = {**SPEC, 'validators': [{'name': 'port', 'pattern': r'\d{1,5}'}]}
        response = self.client.post(reverse(self.url), {'data': json.dumps(spec)})
        self.assertContains(response, 'evidence validators')
        self.assertFalse(ChangeTemplate.objects.exists())

    @unittest.skipUnless(EXAMPLE.exists(), 'examples/ is only in the repository')
    def test_import_example(self):
        self.grant('evidencevalidator')  # the example brings its "hostname" validator
        spec = json.loads(EXAMPLE.read_text())
        self.client.post(reverse(self.url), {'data': json.dumps(spec)})
        template = ChangeTemplate.objects.get(name=spec['name'])
        self.assertEqual(template.questions.count(), len(spec['questions']))
        self.assertEqual(template.items.count(), len(spec['items']))

    def test_invalid_specification(self):
        self.grant()
        response = self.client.post(reverse(self.url), {'data': '{"name": "X", "items": [{"code": "1"}]}'})
        self.assertHttpStatus(response, 200)
        self.assertContains(response, 'phase')
        self.assertFalse(ChangeTemplate.objects.exists())
