# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""Blank request form of a template as a fillable PDF."""
import re

from django.test import override_settings
from django.urls import reverse

from .test_workflow import CONFIG, WorkflowBase
from netbox_change_workflow import request_pdf
from netbox_change_workflow.models import TemplateQuestion


def field_names(pdf):
    return set(re.findall(rb'/T \((q\.[^)]*|change\.[^)]*)\)', pdf))


@override_settings(PLUGINS_CONFIG=CONFIG)
class RequestPDFTests(WorkflowBase):

    def test_fields(self):
        TemplateQuestion.objects.create(template=self.template, section='X', filled_by='executor', code='X1',
                                        label='Executor only', type='text', position=50)
        TemplateQuestion.objects.create(template=self.template, section='A', code='B9', label='Many', type='select',
                                        choices='\n'.join(f'v{i} – value ≠ {i}' for i in range(20)), position=6)
        pdf = request_pdf.build(self.template, self.requester)
        self.assertTrue(pdf.startswith(b'%PDF'))
        self.assertIn(b'/AcroForm', pdf)
        names = field_names(pdf)
        for name in (b'q.A2', b'q.B1', b'q.E1', b'q.E2', b'q.B9', b'q.C6.1.type', b'q.C6.3.mount',
                     b'change.requester', b'change.rollback_plan'):
            self.assertIn(name, names)
        self.assertNotIn(b'q.X1', names)  # executor questions are not part of the request
        self.assertNotIn(b'change.title', names)  # the template builds the title
        self.assertIn(b'/FT /Ch', pdf)  # a long list becomes a drop-down
        self.assertIn(b'Delete the VM', pdf)  # template default texts prefilled

    def test_view(self):
        url = reverse('plugins:netbox_change_workflow:changetemplate_pdf', args=[self.template.pk])
        self.client.force_login(self.requester)  # no view permission on templates
        self.assertEqual(self.client.get(url).status_code, 403)
        self.client.force_login(self.admin1)
        self.admin1.is_superuser = True
        self.admin1.save()
        response = self.client.get(url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response['Content-Type'], 'application/pdf')
        self.assertIn('new-vm.pdf', response['Content-Disposition'])
        page = self.client.get(self.template.get_absolute_url())
        self.assertContains(page, url)
