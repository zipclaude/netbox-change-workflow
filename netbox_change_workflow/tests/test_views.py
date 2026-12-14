# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""UI views of the configuration models, with NetBox's standard view test cases."""
from utilities.testing import ViewTestCases

from netbox_change_workflow.models import ChangeTemplate, ChoiceList


class PluginURLMixin:
    def _get_base_url(self):
        return f'plugins:{self.model._meta.app_label}:{self.model._meta.model_name}_{{}}'


class ChangeTemplateViewTest(
    PluginURLMixin,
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
        ChangeTemplate.objects.bulk_create(
            [ChangeTemplate(name=f'Template {i}', change_type='normal') for i in range(1, 4)]
        )
        cls.form_data = {
            'name': 'Template X',
            'change_type': 'standard',
            'description': 'A standard change',
            'title_template': '',
            'is_active': True,
        }


class ChoiceListViewTest(
    PluginURLMixin,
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
        ChoiceList.objects.bulk_create([ChoiceList(name=f'List {i}') for i in range(1, 4)])
        cls.form_data = {'name': 'List X', 'description': 'Another list'}
