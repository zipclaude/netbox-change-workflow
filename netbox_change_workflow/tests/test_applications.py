# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""Applications: the question of the request form, the additions made by the approval, the supplier table."""
import datetime
import unittest
from io import StringIO

from django.apps import apps
from django.core.exceptions import ValidationError
from django.core.management import call_command
from django.db import transaction
from django.http import QueryDict
from django.test import override_settings
from django.urls import reverse

from core.models import ObjectType
from dcim.models import Manufacturer
from extras.models import JournalEntry
from tenancy.models import Tenant
from users.models import ObjectPermission, User
from utilities.exceptions import AbortRequest
from utilities.testing import APIViewTestCases, TestCase, ViewTestCases
from virtualization.models import Cluster, ClusterType, VirtualMachine

from .test_views import PluginURLMixin
from .test_workflow import CONFIG, WorkflowBase
from netbox_change_workflow import answers, applications, workflow
from netbox_change_workflow.forms import ApplicationForm, ChangeForm
from netbox_change_workflow.graphql.types import ApplicationInstallationType, ApplicationType, SupplierType
from netbox_change_workflow.models import (
    Application,
    ApplicationInstallation,
    Change,
    ChangeObject,
    Supplier,
    TemplateQuestion,
)


def config(**settings):
    return {**CONFIG, 'netbox_change_workflow': {**CONFIG['netbox_change_workflow'], **settings}}


LOCAL = config(supplier_model='netbox_change_workflow.supplier')
LIFECYCLE = apps.is_installed('netbox_lifecycle')


def make_vms(count):
    cluster = Cluster.objects.create(name='Cluster', type=ClusterType.objects.create(name='Type', slug='type'))
    return [VirtualMachine.objects.create(name=f'vm{i}', cluster=cluster) for i in range(1, count + 1)]


@override_settings(PLUGINS_CONFIG=LOCAL)
class ApplicationQuestionTests(WorkflowBase):

    @classmethod
    def setUpTestData(cls):
        super().setUpTestData()
        q = {'template': cls.template, 'section': 'B'}
        TemplateQuestion.objects.create(code='B5', label='Applications', type='applications',
                                        object_filter='tenant_id=A2', position=10, **q)
        TemplateQuestion.objects.create(code='D4', label='Application owner', type='text', required=True,
                                        condition='B5 not empty', position=11, **q)
        cls.other = Tenant.objects.create(name='Other', slug='other')
        cls.supplier = Supplier.objects.create(name='Initech')
        cls.erp = Application.objects.create(name='ERP', supplier=cls.supplier)
        cls.own = Application.objects.create(name='Portal', tenant=cls.tenant)
        cls.foreign = Application.objects.create(name='Secret portal', tenant=cls.other)
        cls.old = Application.objects.create(name='Old', is_active=False)

    def setUp(self):
        self.base = {'E1': 'No', 'C6': [{'type': 'SSD', 'gb': 10}]}

    def request(self, apps_, **extra):
        return self.make_change(**self.base, B5=apps_, **extra)

    def form(self, data, instance=None):
        query = QueryDict(mutable=True)
        for k, v in {'template': self.template.pk, 'urgency': 'medium', 'impact': 'medium', 'q_A2': self.tenant.pk,
                     'q_B1': 'app – App', 'q_E1': 'No', 'q_C6-0-type': 'SSD', 'q_C6-0-gb': '10', **data}.items():
            query.setlist(k, v if isinstance(v, list) else [v])
        return ChangeForm(query, instance=instance or Change(requester=self.requester))

    # the request

    def test_owner_asked_only_with_applications(self):
        form = self.form({})
        self.assertNotIn('q_D4', form.fields)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertNotIn('B5', form.answers)
        self.assertIn('q_D4', self.form({'q_B5': [str(self.erp.pk)]}).fields)
        self.assertIn('q_D4', self.form({'q_B5-0-name': 'New one'}).fields)

    def test_rerender_keeps_the_input(self):
        initial = {'template': self.template.pk, 'q_A2': str(self.tenant.pk), 'q_B5': str(self.erp.pk),
                   'q_B5-0-name': 'CRM', 'q_B5-0-supplier': 'Globex <x>', 'q_B5-1-name': ''}
        html = str(ChangeForm(initial=initial, instance=Change(requester=self.requester))['q_B5'])
        self.assertIn(f'<option value="{self.erp.pk}" selected>ERP – Initech</option>', html)
        self.assertIn('value="CRM"', html)
        self.assertIn('Globex &lt;x&gt;', html)
        self.assertIn('<details class="mt-2" open>', html)
        self.assertIn('q_B5-1-name', html)  # a further empty block
        self.assertNotIn('q_B5-2-name', html)

    def test_dedicated_applications_only_for_their_tenant(self):
        html = str(self.form({})['q_B5'])
        self.assertIn('Portal', html)
        self.assertNotIn('Secret portal', html)
        self.assertNotIn('>Old<', html)
        for pk in (self.foreign.pk, self.old.pk, 999999, 'x'):
            with self.subTest(pk=pk), self.assertRaises(ValidationError):
                self.request([pk], D4='Me')
        self.assertNotIn('Portal', str(self.form({'q_A2': self.other.pk})['q_B5'].as_widget()).replace(
            'Secret portal', ''))

    def test_form_saves_known_and_proposed(self):
        form = self.form({'q_B5': [str(self.erp.pk), str(self.own.pk)], 'q_B5-0-name': ' CRM ',
                          'q_B5-0-supplier': 'Globex', 'q_B5-0-dedicated': 'yes',
                          'q_B5-0-support_end': '2030-01-31', 'q_B5-1-name': '', 'q_D4': 'Me'})
        self.assertTrue(form.is_valid(), form.errors)
        self.assertEqual(form.answers['B5'], [
            {'id': self.erp.pk, 'display': 'ERP'}, {'id': self.own.pk, 'display': 'Portal'},
            {'display': 'CRM', 'proposal': {'name': 'CRM', 'supplier': 'Globex', 'support_end': '2030-01-31',
                                            'dedicated': True}}])
        change = form.save()
        # edited again: the proposal is still there
        html = str(ChangeForm(instance=Change.objects.get(pk=change.pk))['q_B5'])
        self.assertIn('value="CRM"', html)
        self.assertIn('<option value="yes" selected>', html)
        self.assertFalse(Application.objects.filter(name='CRM').exists())

    def test_invalid_proposals(self):
        for row in ({'supplier': 'X'}, {'name': 'erp'}, {'name': 'old'}, {'name': 'A', 'support_end': '31/12/2030'},
                    {'name': 'A', 'support_channel': 'password: hunter2x!'}, {'name': 'A' * 101},
                    {'name': 'A', 'supplier': 'B' * 101}):
            with self.subTest(row=row), self.assertRaises(ValidationError):
                self.request([{'proposal': row}], D4='Me')
        with self.assertRaises(ValidationError):
            self.request([{'proposal': {'name': 'A'}}, {'proposal': {'name': 'a'}}], D4='Me')
        with self.assertRaises(ValidationError):
            self.request('ERP', D4='Me')
        with self.assertRaises(ValidationError):  # the condition holds: the owner is required
            self.request([self.erp.pk])
        # the name of an application of another tenant is free, and not revealed
        self.request([{'proposal': {'name': 'Secret portal'}}], D4='Me')

    def test_deactivated_application_kept_by_its_change(self):
        change = self.request([self.erp.pk], D4='Me')
        Application.objects.filter(pk=self.erp.pk).update(is_active=False)
        kept = answers.validate(self.template, {**self.base, 'A2': self.tenant.pk, 'B1': 'app – App',
                                                'B5': change.answers['B5'], 'D4': 'Me'}, stored=change.answers)
        self.assertEqual(kept['B5'], [{'id': self.erp.pk, 'display': 'ERP'}])

    def test_question_definition(self):
        question = TemplateQuestion(template=self.template, section='B', code='B6', label='x', type='applications')
        question.full_clean()
        for wrong in ('site_id=A2', 'tenant_id=A2, site_id=B1'):
            question.object_filter = wrong
            with self.assertRaises(ValidationError):
                question.full_clean()
        # without the tenant only the general applications are offered
        question.object_filter = ''
        field = answers.build_field(question)
        self.assertEqual([a.name for a in field.queryset], ['ERP'])
        self.assertNotIn('dedicated', str(field.widget.render('q_B6', [])))

    # the approval

    PROPOSAL = {'name': 'CRM', 'supplier': 'Globex', 'dedicated': 'yes', 'support_channel': 'help@globex.example',
                'support_end': '2030-01-31', 'update_channel': 'RSS', 'internal_contact': 'Ann'}

    def submit(self, *proposals):
        change = self.request([self.erp.pk, *({'proposal': p} for p in proposals)], D4='Me')
        return workflow.transition(change, 'submit', self.requester)

    def test_approval_adds_application_and_supplier(self):
        change = self.submit(self.PROPOSAL, {'name': 'Tool', 'supplier': 'INITECH'})
        self.assertEqual(applications.pending(change), [
            {'name': 'CRM', 'supplier': 'Globex', 'new_supplier': True},
            {'name': 'Tool', 'supplier': 'INITECH', 'new_supplier': False}])
        self.client.force_login(self.admin1)
        page = self.client.get(change.get_absolute_url())
        self.assertContains(page, 'The approval also adds these applications')
        self.assertContains(page, 'help@globex.example')
        self.assertFalse(Application.objects.filter(name='CRM').exists())

        change = workflow.transition(change, 'approve', self.admin1)
        crm = Application.objects.get(name='CRM')
        self.assertEqual((str(crm.supplier), crm.supplier_name, crm.tenant, crm.support_end, crm.internal_contact),
                         ('Globex', 'Globex', self.tenant, datetime.date(2030, 1, 31), 'Ann'))
        tool = Application.objects.get(name='Tool')
        self.assertEqual((tool.supplier, tool.tenant), (self.supplier, None))
        self.assertEqual([e['id'] for e in change.answers['B5']], [self.erp.pk, crm.pk, tool.pk])
        self.assertEqual(applications.pending(change), [])
        entry = JournalEntry.objects.filter(assigned_object_id=change.pk).order_by('-pk').first()
        self.assertIn('Application added: CRM', entry.comments)
        self.assertIn('Supplier added: Globex', entry.comments)
        self.assertNotIn('Initech', entry.comments)
        self.assertContains(self.client.get(change.get_absolute_url()), 'added by this change')
        for mode in ('full', 'request', 'worksheet'):
            self.assertHttpOk(reverse('plugins:netbox_change_workflow:change_print', args=[change.pk]) +
                              f'?mode={mode}')
        self.client.force_login(User.objects.create_superuser(username='root'))
        self.assertHttpOk(reverse('plugins:netbox_change_workflow:changetemplate_pdf', args=[self.template.pk]))

    def assertHttpOk(self, url):
        self.assertEqual(self.client.get(url).status_code, 200)

    def test_rejection_adds_nothing(self):
        change = self.submit(self.PROPOSAL)
        workflow.transition(change, 'reject', self.admin1, comment='No')
        self.assertFalse(Application.objects.filter(name='CRM').exists())
        self.assertFalse(Supplier.objects.filter(name='Globex').exists())

    def test_application_added_meanwhile_is_reused(self):
        change = self.submit(self.PROPOSAL)
        existing = Application.objects.create(name='crm')
        change = workflow.transition(change, 'approve', self.admin1)
        self.assertEqual(change.answers['B5'][1]['id'], existing.pk)
        self.assertEqual(Application.objects.filter(name__iexact='crm').count(), 1)

    def test_standard_and_emergency_changes(self):
        for kind, steps in (('standard', ('start_preauthorized',)),
                            ('emergency', ('start_preauthorized', 'approve_late'))):
            change = self.submit({'name': kind})
            Change.objects.filter(pk=change.pk).update(change_type=kind)
            for i, step in enumerate(steps, start=1):
                workflow.transition(change, step, self.admin1)
                self.assertEqual(Application.objects.filter(name=kind).exists(), i == len(steps), (kind, step))

    def test_installations_recorded(self):
        change = self.submit({'name': 'CRM'})
        change = workflow.transition(change, 'approve', self.admin1)
        self.assertEqual(applications.record_installations(change), [])  # no VM yet
        vms = make_vms(3)
        ChangeObject.objects.create(change=change, object=vms[0], role='created')
        ChangeObject.objects.create(change=change, object=vms[1], role='involved')
        self.assertEqual([str(i) for i in applications.record_installations(change)], ['CRM → vm1', 'ERP → vm1'])
        # a correction made by hand is not undone by the next merge or by the closure
        ApplicationInstallation.objects.get(application=self.erp).delete()
        ChangeObject.objects.create(change=change, object=vms[2], role='created')
        self.assertEqual([str(i) for i in applications.record_installations(change)], ['CRM → vm3', 'ERP → vm3'])
        self.assertEqual(ApplicationInstallation.objects.filter(change=change).count(), 3)

    def test_closure_records_the_vm_linked_by_hand(self):
        change = self.submit()
        vm = make_vms(1)[0]
        ChangeObject.objects.create(change=change, object=vm, role='created')
        Change.objects.filter(pk=change.pk).update(status='verifying')
        change.checklist.update(status='done')
        workflow.transition(change, 'close', self.admin2, outcome='success', closure_summary='Done')
        self.assertEqual(ApplicationInstallation.objects.get().virtual_machine, vm)
        self.assertIn('ERP → vm1', JournalEntry.objects.filter(assigned_object_id=change.pk).order_by('-pk')[0].comments)

    def test_vm_to_modify(self):
        vm = make_vms(1)[0]
        TemplateQuestion.objects.create(template=self.template, section='B', code='V1', label='VM', position=12,
                                        type='virtual_machine', target='virtual_machine')
        change = self.request([self.erp.pk], D4='Me', V1=vm.pk)
        self.assertEqual([i.virtual_machine for i in applications.record_installations(change)], [vm])

    def test_title_uses_the_names(self):
        self.template.title_template = 'VM {B5}'
        self.assertEqual(answers.render_title(self.template, {'B5': [
            {'id': 1, 'display': 'ERP'}, {'display': 'CRM', 'proposal': {'name': 'CRM', 'supplier': 'X'}}]}),
            'VM ERP, CRM')

    def test_conditions_on_a_name(self):
        from netbox_change_workflow.conditions import evaluate
        value = {'B5': [{'id': 1, 'display': 'ERP'}]}
        self.assertTrue(evaluate('B5 = ERP', value))
        self.assertFalse(evaluate('B5 empty', value))
        self.assertTrue(evaluate('B5 empty', {}))


@override_settings(PLUGINS_CONFIG=LOCAL)
class SupplierTableTests(TestCase):

    def test_supplier_in_use_is_protected_and_renamed(self):
        supplier = Supplier.objects.create(name='Initech')
        application = Application.objects.create(name='ERP', supplier=supplier)
        with self.assertRaises(AbortRequest), transaction.atomic():
            supplier.delete()
        supplier.name = 'Initrode'
        supplier.save()
        application.refresh_from_db()
        self.assertEqual(application.supplier_name, 'Initrode')
        application.supplier = None
        application.save()
        self.assertEqual(application.supplier_name, '')
        supplier.delete()

    def test_names(self):
        tenant = Tenant.objects.create(name='Acme', slug='acme')
        Application.objects.create(name='ERP')
        Application.objects.create(name='ERP', tenant=tenant)  # one for everybody and one of the tenant
        for tenant_ in (None, tenant):
            with self.assertRaises(ValidationError):
                Application(name='erp', tenant=tenant_).full_clean()

    def test_support_end(self):
        application = Application(name='ERP', supplier_name='X', support_end=datetime.date(2020, 1, 1))
        self.assertTrue(application.support_expired)
        self.assertIn('support ended on 2020-01-01', application.label)

    @override_settings(PLUGINS_CONFIG=config(supplier_model='dcim.manufacturer'))
    def test_other_table_and_move(self):
        self.assertFalse(applications.uses_local_suppliers())
        local = Supplier.objects.create(name='Initech Ltd')
        application = Application.objects.create(name='ERP', supplier=local)
        out = StringIO()
        call_command('move_suppliers', '--dry-run', stdout=out)
        application.refresh_from_db()
        self.assertEqual(application.supplier, local)
        call_command('move_suppliers', stdout=out)
        application = Application.objects.get(pk=application.pk)
        self.assertEqual(application.supplier, Manufacturer.objects.get(slug='initech-ltd'))
        form = ApplicationForm(instance=application)
        self.assertEqual(form.fields['supplier'].queryset.model, Manufacturer)
        self.assertEqual(form.initial['supplier'], application.supplier_id)
        form = ApplicationForm({'name': 'ERP', 'supplier': ''}, instance=application)
        self.assertTrue(form.is_valid(), form.errors)
        self.assertIsNone(form.save().supplier)

    @unittest.skipUnless(LIFECYCLE, 'netbox-lifecycle is not installed')
    @override_settings(PLUGINS_CONFIG=config())
    def test_lifecycle_vendors(self):
        from netbox_lifecycle.models import Vendor
        self.assertIs(applications.supplier_model(), Vendor)
        vendor, created = applications.get_or_create_supplier('Initech')
        self.assertTrue(created)
        self.assertIsInstance(vendor, Vendor)
        application = Application.objects.create(name='ERP', supplier=vendor)
        with self.assertRaises(AbortRequest), transaction.atomic():
            vendor.delete()
        vendor.name = 'Initrode'
        vendor.save()
        application.refresh_from_db()
        self.assertEqual(application.supplier_name, 'Initrode')
        self.assertFalse(Supplier.objects.exists())

    @unittest.skipIf(LIFECYCLE, 'netbox-lifecycle is installed')
    @override_settings(PLUGINS_CONFIG=config())
    def test_local_by_default(self):
        self.assertTrue(applications.uses_local_suppliers())


class InstallationTests(TestCase):

    def setUp(self):
        self.client.force_login(User.objects.create_superuser(username='root'))

    def test_pages_show_both_sides(self):
        vm = make_vms(1)[0]
        application = Application.objects.create(name='ERP')
        ApplicationInstallation.objects.create(application=application, virtual_machine=vm)
        self.assertContains(self.client.get(application.get_absolute_url()), vm.get_absolute_url())
        self.assertContains(self.client.get(vm.get_absolute_url()), application.get_absolute_url())

    def test_hidden_vms_are_not_listed(self):
        vm = make_vms(1)[0]
        application = Application.objects.create(name='ERP')
        ApplicationInstallation.objects.create(application=application, virtual_machine=vm)
        user = User.objects.create_user(username='reader')
        permission = ObjectPermission.objects.create(name='p', actions=['view'])
        permission.users.add(user)
        permission.object_types.set(ObjectType.objects.filter(
            app_label='netbox_change_workflow', model__in=('application', 'applicationinstallation')))
        self.client.force_login(user)
        response = self.client.get(application.get_absolute_url())
        self.assertContains(response, 'ERP')
        self.assertNotContains(response, vm.get_absolute_url())

    def test_vm_deletion(self):
        first, second = make_vms(2)
        application = Application.objects.create(name='ERP')
        for vm in (first, second):
            ApplicationInstallation.objects.create(application=application, virtual_machine=vm)
        first.delete()
        self.assertEqual([i.virtual_machine for i in application.installations.all()], [second])
        applications._vm_deleted(VirtualMachine, second, using='schema_branch')  # in a branch: nothing happens yet
        self.assertEqual(application.installations.count(), 1)

    def test_dedicated_application_only_on_vms_of_its_tenant(self):
        acme, other = (Tenant.objects.create(name=n, slug=n) for n in ('acme', 'other'))
        vm = make_vms(1)[0]
        installation = ApplicationInstallation(
            application=Application.objects.create(name='Portal', tenant=acme), virtual_machine=vm)
        installation.full_clean()
        vm.tenant = other
        with self.assertRaises(ValidationError):
            installation.full_clean()


class StandardViewTests(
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
    class Meta:
        abstract = True


class SupplierViewTest(StandardViewTests):
    model = Supplier

    @classmethod
    def setUpTestData(cls):
        items = Supplier.objects.bulk_create([Supplier(name=f'Supplier {i}') for i in range(1, 4)])
        cls.csv_update_data = ('id,description', *(f'{s.pk},Updated {s.pk}' for s in items))
        cls.form_data = {'name': 'Supplier X', 'description': 'Another one'}
        cls.csv_data = ('name,description', 'Imported 1,a', 'Imported 2,b', 'Imported 3,c')
        cls.bulk_edit_data = {'description': 'Bulk edited'}


@override_settings(PLUGINS_CONFIG=LOCAL)
class ApplicationViewTest(StandardViewTests):
    model = Application

    @classmethod
    def setUpTestData(cls):
        tenant = Tenant.objects.create(name='Acme', slug='acme')
        supplier = Supplier.objects.create(name='Initech')
        items = [Application.objects.create(name=f'Application {i}', supplier=supplier) for i in range(1, 4)]
        cls.csv_update_data = ('id,description', *(f'{a.pk},Updated {a.pk}' for a in items))
        cls.form_data = {'name': 'Application X', 'tenant': tenant.pk, 'support_channel': 'https://example.com',
                         'support_end': datetime.date(2030, 1, 31), 'is_active': True}
        cls.csv_data = ('name,supplier,tenant,support_end', 'Imported 1,Initech,,', 'Imported 2,,Acme,2030-01-31',
                        'Imported 3,Initech,Acme,')
        cls.bulk_edit_data = {'internal_contact': 'Ann', 'is_active': False}


class SupplierAPITest(APIViewTestCases.APIViewTestCase):
    model = Supplier
    view_namespace = 'plugins-api:netbox_change_workflow'
    type_class = SupplierType
    graphql_base_name = 'supplier'
    brief_fields = ['description', 'display', 'id', 'name', 'url']
    create_data = [{'name': f'Supplier {i}'} for i in range(4, 7)]
    bulk_update_data = {'description': 'Updated'}
    bulk_update_invalid_data = {'name': ''}

    @classmethod
    def setUpTestData(cls):
        Supplier.objects.bulk_create([Supplier(name=f'Supplier {i}') for i in range(1, 4)])


@override_settings(PLUGINS_CONFIG=LOCAL)
class ApplicationAPITest(APIViewTestCases.APIViewTestCase):
    model = Application
    view_namespace = 'plugins-api:netbox_change_workflow'
    type_class = ApplicationType
    graphql_base_name = 'application'
    brief_fields = ['description', 'display', 'id', 'name', 'url']
    bulk_update_data = {'internal_contact': 'Ann'}
    bulk_update_invalid_data = {'supplier_id': 999999}

    @classmethod
    def setUpTestData(cls):
        tenant = Tenant.objects.create(name='Acme', slug='acme')
        supplier = Supplier.objects.create(name='Initech')
        for i in range(1, 4):
            Application.objects.create(name=f'Application {i}', supplier=supplier)
        cls.create_data = [
            {'name': 'Application 4', 'supplier_id': supplier.pk},
            {'name': 'Application 5', 'tenant': tenant.pk, 'support_end': '2030-01-31'},
            {'name': 'Application 6', 'supplier_id': None},
        ]


class ApplicationInstallationViewTest(
    PluginURLMixin,
    ViewTestCases.BulkDeleteObjectsViewTestCase,
    ViewTestCases.CreateObjectViewTestCase,
    ViewTestCases.EditObjectViewTestCase,
    ViewTestCases.DeleteObjectViewTestCase,
):
    model = ApplicationInstallation

    @classmethod
    def setUpTestData(cls):
        vms = make_vms(4)
        application = Application.objects.create(name='ERP')
        for vm in vms[:3]:
            ApplicationInstallation.objects.create(application=application, virtual_machine=vm)
        cls.form_data = {'application': application.pk, 'virtual_machine': vms[3].pk}


class ApplicationInstallationAPITest(APIViewTestCases.APIViewTestCase):
    model = ApplicationInstallation
    view_namespace = 'plugins-api:netbox_change_workflow'
    type_class = ApplicationInstallationType
    graphql_base_name = 'application_installation'
    brief_fields = ['application', 'display', 'id', 'url', 'virtual_machine']

    @classmethod
    def setUpTestData(cls):
        vms = make_vms(6)
        application = Application.objects.create(name='ERP')
        other = Application.objects.create(name='CRM')
        for vm in vms[:3]:
            ApplicationInstallation.objects.create(application=application, virtual_machine=vm)
        cls.create_data = [{'application': application.pk, 'virtual_machine': vm.pk} for vm in vms[3:]]
        cls.update_data = {'application': other.pk}
        cls.bulk_update_data = {'application': other.pk}


del StandardViewTests
