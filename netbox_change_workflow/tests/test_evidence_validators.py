# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""Evidence validators managed as data (database first, then PLUGINS_CONFIG)."""
from django.conf import settings
from django.core.exceptions import ValidationError
from django.test import TestCase, override_settings

from netbox_change_workflow import validators
from netbox_change_workflow.forms import ChecklistTemplateItemForm
from netbox_change_workflow.models import ChangeTemplate, ChecklistTemplateItem, EvidenceValidator
from netbox_change_workflow.template_import import TemplateImporter, TemplateImportError

CONFIG = {**settings.PLUGINS_CONFIG, 'netbox_change_workflow': {
    'evidence_validators': {'legacy': {'pattern': r'\d+', 'message': 'digits only'},
                            'both': {'pattern': 'config', 'message': 'from config'}},
}}


@override_settings(PLUGINS_CONFIG=CONFIG)
class EvidenceValidatorTests(TestCase):

    @classmethod
    def setUpTestData(cls):
        cls.template = ChangeTemplate.objects.create(name='T')
        EvidenceValidator.objects.create(name='vlan', pattern=r'lan-\d{2}-[a-z]{2,8}', message='Bad VLAN name')
        EvidenceValidator.objects.create(name='both', pattern='database', message='from the database')

    def test_model_checks(self):
        for fields, error in (({'name': 'x', 'pattern': '('}, 'pattern'),
                              ({'name': 'x', 'pattern': 'a+', 'examples': 'aaa\nbbb'}, 'examples'),
                              ({'name': '1x', 'pattern': 'a'}, 'name')):
            with self.subTest(error), self.assertRaises(ValidationError) as ctx:
                EvidenceValidator(**fields).full_clean()
            self.assertIn(error, ctx.exception.message_dict)
        EvidenceValidator(name='ok', pattern='a+', examples='a\naa\n').full_clean()

    def test_database_then_configuration(self):
        validators.validate('vlan', ' lan-13-prod ')
        with self.assertRaisesMessage(ValidationError, 'Bad VLAN name'):
            validators.validate('vlan', 'lan-13-produzione1')
        validators.validate('legacy', '42')  # only in the configuration
        validators.validate('both', 'database')  # the database wins over the configuration
        with self.assertRaisesMessage(ValidationError, 'from the database'):
            validators.validate('both', 'config')
        self.assertEqual(validators.names(), ['both', 'legacy', 'vlan'])

    def test_item_needs_a_known_validator(self):
        item = ChecklistTemplateItem(template=self.template, phase='1', code='1.1', title='x',
                                     evidence_validator='missing')
        with self.assertRaisesMessage(ValidationError, 'Unknown evidence validator'):
            item.full_clean()
        item.evidence_validator = 'legacy'
        item.full_clean()

    def test_item_form_offers_the_validators(self):
        form = ChecklistTemplateItemForm()
        self.assertEqual([c[0] for c in form.fields['evidence_validator'].choices], ['', 'both', 'legacy', 'vlan'])

    def test_template_file_brings_its_validators(self):
        spec = {'name': 'Net', 'validators': [{'name': 'vid', 'pattern': r'\d{1,4}', 'message': 'VLAN ID',
                                                'examples': ['10', '4094']}],
                'items': [{'code': '1.1', 'phase': '1', 'title': 'VLAN ID', 'evidence_validator': 'vid'}]}
        TemplateImporter().run(spec)
        self.assertEqual(EvidenceValidator.objects.get(name='vid').examples, '10\n4094')
        importer = TemplateImporter()
        importer.run({**spec, 'validators': [{**spec['validators'][0], 'message': 'VLAN ID 1-4094'}]})
        self.assertEqual(EvidenceValidator.objects.get(name='vid').message, 'VLAN ID 1-4094')
        self.assertIn(('info', 'Validators: 0 created, 1 updated, 0 unchanged'), importer.messages)
        with self.assertRaisesMessage(TemplateImportError, 'Item 1.1: evidence_validator'):
            TemplateImporter().run({'name': 'Net2', 'items': [{**spec['items'][0], 'evidence_validator': 'nope'}]})
        with self.assertRaisesMessage(TemplateImportError, 'Validator "bad": examples'):
            TemplateImporter().run({'name': 'Net3', 'validators': [{'name': 'bad', 'pattern': 'a', 'examples': 'b'}],
                                    'items': []})
