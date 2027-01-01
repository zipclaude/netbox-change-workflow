# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

import django_filters
from django.contrib.auth import get_user_model
from django.db.models import Q

from netbox.filtersets import NetBoxModelFilterSet
from tenancy.models import Tenant
from utilities.filtersets import register_filterset
from virtualization.models import VirtualMachine

from .choices import (
    ChangeObjectRoleChoices,
    ChangeStatusChoices,
    ChangeTypeChoices,
    ChecklistItemStatusChoices,
    ImpactChoices,
    LevelChoices,
)
from .models import (
    Application,
    ApplicationInstallation,
    Approval,
    Change,
    ChangeObject,
    ChangeTemplate,
    ChecklistItem,
    ChecklistTemplateItem,
    ChoiceList,
    ChoiceListItem,
    EvidenceValidator,
    Supplier,
    TemplateQuestion,
)


@register_filterset
class ChangeTemplateFilterSet(NetBoxModelFilterSet):
    change_type = django_filters.MultipleChoiceFilter(choices=ChangeTypeChoices)

    class Meta:
        model = ChangeTemplate
        fields = ('id', 'name', 'change_type', 'is_active')

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(name__icontains=value) | Q(description__icontains=value))


@register_filterset
class ChecklistTemplateItemFilterSet(NetBoxModelFilterSet):
    template_id = django_filters.ModelMultipleChoiceFilter(queryset=ChangeTemplate.objects.all())

    class Meta:
        model = ChecklistTemplateItem
        fields = ('id', 'phase', 'code', 'performer', 'requirement', 'binding', 'evidence_required')

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(title__icontains=value) | Q(code__icontains=value) | Q(phase__icontains=value))


@register_filterset
class ChangeFilterSet(NetBoxModelFilterSet):
    status = django_filters.MultipleChoiceFilter(choices=ChangeStatusChoices)
    change_type = django_filters.MultipleChoiceFilter(choices=ChangeTypeChoices)
    urgency = django_filters.MultipleChoiceFilter(choices=LevelChoices)
    impact = django_filters.MultipleChoiceFilter(choices=ImpactChoices)
    template_id = django_filters.ModelMultipleChoiceFilter(queryset=ChangeTemplate.objects.all())
    tenant_id = django_filters.ModelMultipleChoiceFilter(queryset=Tenant.objects.all())
    assignee_id = django_filters.ModelMultipleChoiceFilter(queryset=get_user_model().objects.all())
    requester_id = django_filters.ModelMultipleChoiceFilter(queryset=get_user_model().objects.all())

    class Meta:
        model = Change
        fields = ('id', 'title', 'ticket', 'outcome', 'planned_start', 'planned_end')

    def search(self, queryset, name, value):
        value = value.strip()
        if not value:
            return queryset
        q = Q(title__icontains=value) | Q(ticket__icontains=value) | Q(description__icontains=value)
        number = value.upper().removeprefix('CHG-')
        if number.isdigit():
            q |= Q(pk=int(number))
        return queryset.filter(q)


@register_filterset
class ChecklistItemFilterSet(NetBoxModelFilterSet):
    change_id = django_filters.ModelMultipleChoiceFilter(queryset=Change.objects.all())
    status = django_filters.MultipleChoiceFilter(choices=ChecklistItemStatusChoices)

    class Meta:
        model = ChecklistItem
        fields = ('id', 'code', 'performer', 'evidence_required')

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(title__icontains=value) | Q(code__icontains=value))


@register_filterset
class ApprovalFilterSet(NetBoxModelFilterSet):
    change_id = django_filters.ModelMultipleChoiceFilter(queryset=Change.objects.all())

    class Meta:
        model = Approval
        fields = ('id', 'decision')

    def search(self, queryset, name, value):
        return queryset.filter(comment__icontains=value) if value.strip() else queryset


@register_filterset
class ChangeObjectFilterSet(NetBoxModelFilterSet):
    change_id = django_filters.ModelMultipleChoiceFilter(queryset=Change.objects.all())
    role = django_filters.MultipleChoiceFilter(choices=ChangeObjectRoleChoices)

    class Meta:
        model = ChangeObject
        fields = ('id', 'object_type', 'object_type_id', 'object_id')

    def search(self, queryset, name, value):
        return queryset.filter(object_repr__icontains=value) if value.strip() else queryset


@register_filterset
class EvidenceValidatorFilterSet(NetBoxModelFilterSet):
    class Meta:
        model = EvidenceValidator
        fields = ('id', 'name')

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(name__icontains=value) | Q(description__icontains=value)
                               | Q(message__icontains=value))


@register_filterset
class ChoiceListFilterSet(NetBoxModelFilterSet):
    class Meta:
        model = ChoiceList
        fields = ('id', 'name')

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(name__icontains=value) | Q(description__icontains=value))


@register_filterset
class ChoiceListItemFilterSet(NetBoxModelFilterSet):
    choice_list_id = django_filters.ModelMultipleChoiceFilter(queryset=ChoiceList.objects.all())

    class Meta:
        model = ChoiceListItem
        fields = ('id', 'value', 'is_active')

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(value__icontains=value) | Q(comment__icontains=value))


@register_filterset
class TemplateQuestionFilterSet(NetBoxModelFilterSet):
    template_id = django_filters.ModelMultipleChoiceFilter(queryset=ChangeTemplate.objects.all())
    choice_list_id = django_filters.ModelMultipleChoiceFilter(queryset=ChoiceList.objects.all())

    class Meta:
        model = TemplateQuestion
        fields = ('id', 'code', 'section', 'type', 'required', 'target', 'filled_by')

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(label__icontains=value) | Q(code__icontains=value) | Q(section__icontains=value))


@register_filterset
class SupplierFilterSet(NetBoxModelFilterSet):
    class Meta:
        model = Supplier
        fields = ('id', 'name')

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(name__icontains=value) | Q(description__icontains=value))


@register_filterset
class ApplicationFilterSet(NetBoxModelFilterSet):
    tenant_id = django_filters.ModelMultipleChoiceFilter(queryset=Tenant.objects.all(), null_value=None,
                                                         null_label='None')

    class Meta:
        model = Application
        fields = ('id', 'name', 'supplier_id', 'supplier_name', 'support_end', 'internal_contact', 'is_active')

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(name__icontains=value) | Q(description__icontains=value)
                               | Q(supplier_name__icontains=value) | Q(internal_contact__icontains=value))


@register_filterset
class ApplicationInstallationFilterSet(NetBoxModelFilterSet):
    application_id = django_filters.ModelMultipleChoiceFilter(queryset=Application.objects.all())
    virtual_machine_id = django_filters.ModelMultipleChoiceFilter(queryset=VirtualMachine.objects.all())
    change_id = django_filters.ModelMultipleChoiceFilter(queryset=Change.objects.all())

    class Meta:
        model = ApplicationInstallation
        fields = ('id',)

    def search(self, queryset, name, value):
        if not value.strip():
            return queryset
        return queryset.filter(Q(application__name__icontains=value) | Q(virtual_machine__name__icontains=value))
