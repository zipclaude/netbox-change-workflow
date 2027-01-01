# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from datetime import date
from typing import TYPE_CHECKING, Annotated

import strawberry
import strawberry_django
from strawberry import ID
from strawberry_django import BaseFilterLookup, DateFilterLookup, FilterLookup, StrFilterLookup

from netbox.graphql.filters import NetBoxModelFilter

from .. import models

if TYPE_CHECKING:
    from core.graphql.filters import ContentTypeFilter
    from tenancy.graphql.filters import TenantFilter
    from users.graphql.filters import UserFilter
    from virtualization.graphql.filters import VirtualMachineFilter

    from .enums import (
        ApprovalDecisionEnum,
        BindingEnum,
        ChangeObjectRoleEnum,
        ChangeOutcomeEnum,
        ChangeStatusEnum,
        ChangeTypeEnum,
        ChecklistItemStatusEnum,
        LevelEnum,
        PerformerEnum,
        QuestionFilledByEnum,
        QuestionTargetEnum,
        QuestionTypeEnum,
        RequirementEnum,
    )

__all__ = (
    'ApprovalFilter',
    'ChangeFilter',
    'ChangeObjectFilter',
    'ChangeTemplateFilter',
    'ChecklistItemFilter',
    'ChecklistTemplateItemFilter',
    'ChoiceListFilter',
    'EvidenceValidatorFilter',
    'ChoiceListItemFilter',
    'TemplateQuestionFilter',
    'ApplicationFilter',
    'ApplicationInstallationFilter',
    'SupplierFilter',
)

ENUMS = 'netbox_change_workflow.graphql.enums'
FILTERS = 'netbox_change_workflow.graphql.filters'


@strawberry_django.filter_type(models.ChangeTemplate, lookups=True)
class ChangeTemplateFilter(NetBoxModelFilter):
    name: StrFilterLookup | None = strawberry_django.filter_field()
    change_type: BaseFilterLookup[Annotated['ChangeTypeEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    is_active: FilterLookup[bool] | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.ChecklistTemplateItem, lookups=True)
class ChecklistTemplateItemFilter(NetBoxModelFilter):
    template: Annotated['ChangeTemplateFilter', strawberry.lazy(FILTERS)] | None = strawberry_django.filter_field()
    template_id: ID | None = strawberry_django.filter_field()
    code: StrFilterLookup | None = strawberry_django.filter_field()
    phase: StrFilterLookup | None = strawberry_django.filter_field()
    title: StrFilterLookup | None = strawberry_django.filter_field()
    performer: BaseFilterLookup[Annotated['PerformerEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    requirement: BaseFilterLookup[Annotated['RequirementEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    binding: BaseFilterLookup[Annotated['BindingEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )


@strawberry_django.filter_type(models.Change, lookups=True)
class ChangeFilter(NetBoxModelFilter):
    template: Annotated['ChangeTemplateFilter', strawberry.lazy(FILTERS)] | None = strawberry_django.filter_field()
    template_id: ID | None = strawberry_django.filter_field()
    change_type: BaseFilterLookup[Annotated['ChangeTypeEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    title: StrFilterLookup | None = strawberry_django.filter_field()
    status: BaseFilterLookup[Annotated['ChangeStatusEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    requester: Annotated['UserFilter', strawberry.lazy('users.graphql.filters')] | None = (
        strawberry_django.filter_field()
    )
    requester_id: ID | None = strawberry_django.filter_field()
    assignee: Annotated['UserFilter', strawberry.lazy('users.graphql.filters')] | None = (
        strawberry_django.filter_field()
    )
    assignee_id: ID | None = strawberry_django.filter_field()
    tenant: Annotated['TenantFilter', strawberry.lazy('tenancy.graphql.filters')] | None = (
        strawberry_django.filter_field()
    )
    tenant_id: ID | None = strawberry_django.filter_field()
    ticket: StrFilterLookup | None = strawberry_django.filter_field()
    urgency: BaseFilterLookup[Annotated['LevelEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    impact: BaseFilterLookup[Annotated['LevelEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    outcome: BaseFilterLookup[Annotated['ChangeOutcomeEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    branch_name: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.ChecklistItem, lookups=True)
class ChecklistItemFilter(NetBoxModelFilter):
    change: Annotated['ChangeFilter', strawberry.lazy(FILTERS)] | None = strawberry_django.filter_field()
    change_id: ID | None = strawberry_django.filter_field()
    code: StrFilterLookup | None = strawberry_django.filter_field()
    status: BaseFilterLookup[Annotated['ChecklistItemStatusEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    performer: BaseFilterLookup[Annotated['PerformerEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    requirement: BaseFilterLookup[Annotated['RequirementEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    binding: BaseFilterLookup[Annotated['BindingEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    done_by: Annotated['UserFilter', strawberry.lazy('users.graphql.filters')] | None = (
        strawberry_django.filter_field()
    )
    done_by_id: ID | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.Approval, lookups=True)
class ApprovalFilter(NetBoxModelFilter):
    change: Annotated['ChangeFilter', strawberry.lazy(FILTERS)] | None = strawberry_django.filter_field()
    change_id: ID | None = strawberry_django.filter_field()
    approver: Annotated['UserFilter', strawberry.lazy('users.graphql.filters')] | None = (
        strawberry_django.filter_field()
    )
    approver_id: ID | None = strawberry_django.filter_field()
    decision: BaseFilterLookup[Annotated['ApprovalDecisionEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )


@strawberry_django.filter_type(models.ChangeObject, lookups=True)
class ChangeObjectFilter(NetBoxModelFilter):
    change: Annotated['ChangeFilter', strawberry.lazy(FILTERS)] | None = strawberry_django.filter_field()
    change_id: ID | None = strawberry_django.filter_field()
    object_type: Annotated['ContentTypeFilter', strawberry.lazy('core.graphql.filters')] | None = (
        strawberry_django.filter_field()
    )
    object_type_id: ID | None = strawberry_django.filter_field()
    object_id: ID | None = strawberry_django.filter_field()
    object_repr: StrFilterLookup | None = strawberry_django.filter_field()
    role: BaseFilterLookup[Annotated['ChangeObjectRoleEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )


@strawberry_django.filter_type(models.EvidenceValidator, lookups=True)
class EvidenceValidatorFilter(NetBoxModelFilter):
    name: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.ChoiceList, lookups=True)
class ChoiceListFilter(NetBoxModelFilter):
    name: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.ChoiceListItem, lookups=True)
class ChoiceListItemFilter(NetBoxModelFilter):
    choice_list: Annotated['ChoiceListFilter', strawberry.lazy(FILTERS)] | None = strawberry_django.filter_field()
    choice_list_id: ID | None = strawberry_django.filter_field()
    value: StrFilterLookup | None = strawberry_django.filter_field()
    is_active: FilterLookup[bool] | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.TemplateQuestion, lookups=True)
class TemplateQuestionFilter(NetBoxModelFilter):
    template: Annotated['ChangeTemplateFilter', strawberry.lazy(FILTERS)] | None = strawberry_django.filter_field()
    template_id: ID | None = strawberry_django.filter_field()
    section: StrFilterLookup | None = strawberry_django.filter_field()
    code: StrFilterLookup | None = strawberry_django.filter_field()
    type: BaseFilterLookup[Annotated['QuestionTypeEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    target: BaseFilterLookup[Annotated['QuestionTargetEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    filled_by: BaseFilterLookup[Annotated['QuestionFilledByEnum', strawberry.lazy(ENUMS)]] | None = (
        strawberry_django.filter_field()
    )
    choice_list: Annotated['ChoiceListFilter', strawberry.lazy(FILTERS)] | None = strawberry_django.filter_field()
    choice_list_id: ID | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.Supplier, lookups=True)
class SupplierFilter(NetBoxModelFilter):
    name: StrFilterLookup | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.Application, lookups=True)
class ApplicationFilter(NetBoxModelFilter):
    name: StrFilterLookup | None = strawberry_django.filter_field()
    supplier_name: StrFilterLookup | None = strawberry_django.filter_field()
    tenant: Annotated['TenantFilter', strawberry.lazy('tenancy.graphql.filters')] | None = (
        strawberry_django.filter_field()
    )
    tenant_id: ID | None = strawberry_django.filter_field()
    support_end: DateFilterLookup[date] | None = strawberry_django.filter_field()
    is_active: FilterLookup[bool] | None = strawberry_django.filter_field()


@strawberry_django.filter_type(models.ApplicationInstallation, lookups=True)
class ApplicationInstallationFilter(NetBoxModelFilter):
    application: Annotated['ApplicationFilter', strawberry.lazy(FILTERS)] | None = strawberry_django.filter_field()
    application_id: ID | None = strawberry_django.filter_field()
    virtual_machine: Annotated['VirtualMachineFilter', strawberry.lazy('virtualization.graphql.filters')] | None = (
        strawberry_django.filter_field()
    )
    virtual_machine_id: ID | None = strawberry_django.filter_field()
