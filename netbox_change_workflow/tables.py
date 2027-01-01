# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

import django_tables2 as tables
from django.utils.html import format_html
from django.utils.translation import gettext_lazy as _

from netbox.tables import NetBoxTable, columns

from .models import (
    Application,
    ApplicationInstallation,
    Change,
    ChangeObject,
    ChangeTemplate,
    ChecklistTemplateItem,
    ChoiceList,
    ChoiceListItem,
    EvidenceValidator,
    Supplier,
    TemplateQuestion,
)


class ChangeTemplateTable(NetBoxTable):
    name = tables.Column(linkify=True, verbose_name=_('Name'))
    change_type = columns.ChoiceFieldColumn(verbose_name=_('Type'))
    is_active = columns.BooleanColumn(verbose_name=_('Active'))
    items_count = tables.Column(verbose_name=_('Items'), orderable=False, empty_values=())
    tags = columns.TagColumn(url_name='plugins:netbox_change_workflow:changetemplate_list')

    class Meta(NetBoxTable.Meta):
        model = ChangeTemplate
        fields = ('pk', 'id', 'name', 'change_type', 'description', 'is_active', 'items_count', 'tags', 'created',
                  'last_updated')
        default_columns = ('name', 'change_type', 'description', 'is_active', 'items_count')

    def render_items_count(self, record):
        return record.items.count()


class ChecklistTemplateItemTable(NetBoxTable):
    template = tables.Column(linkify=True, verbose_name=_('Template'))
    code = tables.Column(verbose_name=_('Code'))
    title = tables.Column(linkify=True, verbose_name=_('Title'))
    performer = columns.ChoiceFieldColumn(verbose_name=_('Performed by'))
    requirement = columns.ChoiceFieldColumn(verbose_name=_('Requirement'))
    binding = columns.ChoiceFieldColumn(verbose_name=_('Effect on the next items'))
    evidence_required = columns.BooleanColumn(verbose_name=_('Evidence'))

    class Meta(NetBoxTable.Meta):
        model = ChecklistTemplateItem
        fields = ('pk', 'id', 'template', 'position', 'phase', 'code', 'title', 'performer', 'requirement', 'binding',
                  'depends_on', 'evidence_required')
        default_columns = ('position', 'phase', 'code', 'title', 'performer', 'requirement', 'binding',
                           'evidence_required')


class ChangeTable(NetBoxTable):
    number = tables.Column(linkify=True, verbose_name=_('Number'), order_by=('pk',), accessor='pk')
    title = tables.Column(linkify=True, verbose_name=_('Title'))
    template = tables.Column(linkify=True, verbose_name=_('Template'))
    change_type = columns.ChoiceFieldColumn(verbose_name=_('Type'))
    status = columns.ChoiceFieldColumn(verbose_name=_('Status'))
    tenant = tables.Column(linkify=True, verbose_name=_('Tenant'))
    requester = tables.Column(verbose_name=_('Requester'))
    assignee = tables.Column(verbose_name=_('Assignee'))
    urgency = columns.ChoiceFieldColumn(verbose_name=_('Urgency'))
    impact = columns.ChoiceFieldColumn(verbose_name=_('Impact'))
    priority = tables.TemplateColumn(
        verbose_name=_('Priority'),
        orderable=False,
        template_code='{% load helpers %}{% badge record.get_priority_display bg_color=record.get_priority_color %}',
    )
    outcome = columns.ChoiceFieldColumn(verbose_name=_('Outcome'))
    tags = columns.TagColumn(url_name='plugins:netbox_change_workflow:change_list')

    class Meta(NetBoxTable.Meta):
        model = Change
        fields = ('pk', 'id', 'number', 'title', 'template', 'change_type', 'status', 'tenant', 'ticket',
                  'urgency', 'impact', 'priority', 'requester', 'assignee', 'planned_start', 'planned_end',
                  'outcome', 'tags', 'created', 'last_updated')
        default_columns = ('number', 'title', 'change_type', 'status', 'priority', 'tenant', 'ticket', 'assignee',
                           'planned_start')

    def render_number(self, record):
        return record.number


class ChangeObjectTable(NetBoxTable):
    change = tables.Column(linkify=True, verbose_name=_('Change'))
    object_type = columns.ContentTypeColumn(verbose_name=_('Type'))
    object = tables.Column(verbose_name=_('Object'), orderable=False, empty_values=())
    role = columns.ChoiceFieldColumn(verbose_name=_('Role'))
    actions = columns.ActionsColumn(actions=('edit', 'delete'))

    class Meta(NetBoxTable.Meta):
        model = ChangeObject
        fields = ('pk', 'id', 'change', 'object_type', 'object', 'role', 'created')
        default_columns = ('object_type', 'object', 'role')

    def render_object(self, record):
        # The object may have been deleted since: fall back to the stored description.
        obj = record.object
        if obj is None:
            return format_html('<span class="text-muted">{} ({})</span>', record.object_repr, _('deleted'))
        return format_html('<a href="{}">{}</a>', obj.get_absolute_url(), obj)


class EvidenceValidatorTable(NetBoxTable):
    name = tables.Column(linkify=True, verbose_name=_('Name'))
    pattern = tables.Column(verbose_name=_('Pattern'), attrs={'td': {'class': 'font-monospace'}})

    class Meta(NetBoxTable.Meta):
        model = EvidenceValidator
        fields = ('pk', 'id', 'name', 'description', 'pattern', 'message', 'examples', 'created', 'last_updated')
        default_columns = ('name', 'description', 'message')


class ChoiceListTable(NetBoxTable):
    name = tables.Column(linkify=True, verbose_name=_('Name'))
    items_count = tables.Column(verbose_name=_('Values'), orderable=False, empty_values=())

    class Meta(NetBoxTable.Meta):
        model = ChoiceList
        fields = ('pk', 'id', 'name', 'description', 'items_count', 'created', 'last_updated')
        default_columns = ('name', 'description', 'items_count')

    def render_items_count(self, record):
        return record.items.count()


class ChoiceListItemTable(NetBoxTable):
    choice_list = tables.Column(linkify=True, verbose_name=_('Choice list'))
    value = tables.Column(verbose_name=_('Value'))
    is_active = columns.BooleanColumn(verbose_name=_('Active'))
    actions = columns.ActionsColumn(actions=('edit', 'delete'))

    class Meta(NetBoxTable.Meta):
        model = ChoiceListItem
        fields = ('pk', 'id', 'choice_list', 'position', 'value', 'comment', 'is_active')
        default_columns = ('choice_list', 'value', 'comment', 'is_active')


class TemplateQuestionTable(NetBoxTable):
    template = tables.Column(linkify=True, verbose_name=_('Template'))
    code = tables.Column(verbose_name=_('Code'))
    label = tables.Column(verbose_name=_('Label'))
    type = columns.ChoiceFieldColumn(verbose_name=_('Type'))
    choice_list = tables.Column(linkify=True, verbose_name=_('Choice list'))
    required = columns.BooleanColumn(verbose_name=_('Required'))
    condition = tables.Column(verbose_name=_('Shown only if'))
    target = columns.ChoiceFieldColumn(verbose_name=_('Change field'))
    filled_by = columns.ChoiceFieldColumn(verbose_name=_('Filled in by'))
    actions = columns.ActionsColumn(actions=('edit', 'delete'))

    class Meta(NetBoxTable.Meta):
        model = TemplateQuestion
        fields = ('pk', 'id', 'template', 'position', 'section', 'code', 'label', 'filled_by', 'type', 'choice_list',
                  'object_filter', 'required', 'default', 'condition', 'target')
        default_columns = ('section', 'code', 'label', 'filled_by', 'type', 'choice_list', 'required', 'condition',
                           'target')


class SupplierTable(NetBoxTable):
    name = tables.Column(linkify=True, verbose_name=_('Name'))

    class Meta(NetBoxTable.Meta):
        model = Supplier
        fields = ('pk', 'id', 'name', 'description', 'comments', 'created', 'last_updated')
        default_columns = ('name', 'description')


class ApplicationTable(NetBoxTable):
    name = tables.Column(linkify=True, verbose_name=_('Name'))
    supplier = tables.Column(accessor='supplier_name', verbose_name=_('Supplier'))
    tenant = tables.Column(linkify=True, verbose_name=_('Tenant'))
    support_end = columns.DateColumn(verbose_name=_('Support end date'))
    is_active = columns.BooleanColumn(verbose_name=_('Active'))
    tags = columns.TagColumn(url_name='plugins:netbox_change_workflow:application_list')

    class Meta(NetBoxTable.Meta):
        model = Application
        fields = ('pk', 'id', 'name', 'description', 'supplier', 'tenant', 'support_channel', 'support_end',
                  'update_channel', 'internal_contact', 'is_active', 'comments', 'tags', 'created', 'last_updated')
        default_columns = ('name', 'supplier', 'tenant', 'support_channel', 'support_end', 'internal_contact',
                           'is_active')


class ApplicationInstallationTable(NetBoxTable):
    application = tables.Column(linkify=True, verbose_name=_('Application'))
    virtual_machine = tables.Column(linkify=True, verbose_name=_('Virtual machine'))
    status = columns.ChoiceFieldColumn(accessor='virtual_machine__status', verbose_name=_('Status'),
                                       color=lambda record: record.virtual_machine.get_status_color())
    tenant = tables.Column(accessor='virtual_machine__tenant', linkify=True, verbose_name=_('Tenant'))
    change = tables.Column(linkify=True, verbose_name=_('Change'))
    actions = columns.ActionsColumn(actions=('edit', 'delete'))

    class Meta(NetBoxTable.Meta):
        model = ApplicationInstallation
        fields = ('pk', 'id', 'application', 'virtual_machine', 'status', 'tenant', 'change', 'created')
        default_columns = ('application', 'virtual_machine', 'status', 'tenant', 'change')
