# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""Every action button rendered on the plugin pages points to an existing view."""
import re

from django.test import TestCase, override_settings
from django.urls import reverse

from tenancy.models import Tenant
from users.models import User

from netbox_change_workflow.models import (
    Change,
    ChangeObject,
    ChangeTemplate,
    ChecklistTemplateItem,
    ChoiceList,
    ChoiceListItem,
    TemplateQuestion,
)

BROKEN = re.compile(r'(?:href|action|formaction)="(?:[^"]*/)?None[/"?]')
LISTS = ('changetemplate', 'checklisttemplateitem', 'change', 'changeobject', 'choicelist', 'choicelistitem',
         'templatequestion', 'evidencevalidator', 'application', 'applicationinstallation', 'supplier')


@override_settings(EXEMPT_VIEW_PERMISSIONS=['*'], LOGIN_REQUIRED=True)
class ActionButtonTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.user = User.objects.create_user(username='admin', is_superuser=True)
        template = ChangeTemplate.objects.create(name='Template', change_type='normal')
        ChecklistTemplateItem.objects.create(template=template, phase='1', code='1.1', title='Step')
        choice_list = ChoiceList.objects.create(name='Yes / No')
        ChoiceListItem.objects.create(choice_list=choice_list, value='Yes')
        TemplateQuestion.objects.create(template=template, section='A', code='A1', label='Q', type='text')
        tenant = Tenant.objects.create(name='Acme', slug='acme')
        change = Change.objects.create(template=template, title='Change', requester=cls.user, tenant=tenant)
        ChangeObject.objects.create(change=change, object=tenant, role='involved')
        cls.objects = (template, change, choice_list)

    def setUp(self):
        self.client.force_login(self.user)

    def assertNoBrokenLinks(self, url):
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200, url)
        self.assertEqual(BROKEN.findall(response.content.decode()), [], url)

    def test_list_views(self):
        for model in LISTS:
            with self.subTest(model):
                self.assertNoBrokenLinks(reverse(f'plugins:netbox_change_workflow:{model}_list'))

    def test_detail_views(self):
        for obj in self.objects:
            with self.subTest(obj._meta.model_name):
                self.assertNoBrokenLinks(obj.get_absolute_url())
