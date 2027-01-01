# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from typing import TYPE_CHECKING, Annotated

import strawberry
import strawberry_django

from netbox.graphql.types import NetBoxObjectType

from .. import models
from . import filters

if TYPE_CHECKING:
    from netbox.graphql.types import ContentTypeType
    from tenancy.graphql.types import TenantType
    from users.graphql.types import UserType
    from virtualization.graphql.types import VirtualMachineType

__all__ = (
    'ApplicationInstallationType',
    'ApplicationType',
    'ApprovalType',
    'ChangeObjectType',
    'ChangeTemplateType',
    'ChangeType',
    'ChecklistItemType',
    'ChecklistTemplateItemType',
    'ChoiceListItemType',
    'ChoiceListType',
    'EvidenceValidatorType',
    'SupplierType',
    'TemplateQuestionType',
)

TYPES = 'netbox_change_workflow.graphql.types'


@strawberry_django.type(models.ChangeTemplate, fields='__all__', filters=filters.ChangeTemplateFilter,
                        pagination=True)
class ChangeTemplateType(NetBoxObjectType):
    items: list[Annotated['ChecklistTemplateItemType', strawberry.lazy(TYPES)]]
    questions: list[Annotated['TemplateQuestionType', strawberry.lazy(TYPES)]]


@strawberry_django.type(models.ChecklistTemplateItem, fields='__all__', filters=filters.ChecklistTemplateItemFilter,
                        pagination=True)
class ChecklistTemplateItemType(NetBoxObjectType):
    template: Annotated['ChangeTemplateType', strawberry.lazy(TYPES)] | None


@strawberry_django.type(models.Change, fields='__all__', filters=filters.ChangeFilter, pagination=True)
class ChangeType(NetBoxObjectType):
    template: Annotated['ChangeTemplateType', strawberry.lazy(TYPES)] | None
    requester: Annotated['UserType', strawberry.lazy('users.graphql.types')] | None
    assignee: Annotated['UserType', strawberry.lazy('users.graphql.types')] | None
    tenant: Annotated['TenantType', strawberry.lazy('tenancy.graphql.types')] | None
    checklist: list[Annotated['ChecklistItemType', strawberry.lazy(TYPES)]]
    approvals: list[Annotated['ApprovalType', strawberry.lazy(TYPES)]]
    linked_objects: list[Annotated['ChangeObjectType', strawberry.lazy(TYPES)]]

    @strawberry_django.field(only=['id'])
    def number(self) -> str:
        """Change number, e.g. CHG-000042."""
        return self.number

    @strawberry_django.field(only=['urgency', 'impact'])
    def priority(self) -> int:
        """Priority from urgency and impact: 1 (critical) to 5 (planning)."""
        return self.priority


@strawberry_django.type(models.ChecklistItem, fields='__all__', filters=filters.ChecklistItemFilter, pagination=True)
class ChecklistItemType(NetBoxObjectType):
    change: Annotated['ChangeType', strawberry.lazy(TYPES)] | None
    done_by: Annotated['UserType', strawberry.lazy('users.graphql.types')] | None


@strawberry_django.type(models.Approval, fields='__all__', filters=filters.ApprovalFilter, pagination=True)
class ApprovalType(NetBoxObjectType):
    change: Annotated['ChangeType', strawberry.lazy(TYPES)] | None
    approver: Annotated['UserType', strawberry.lazy('users.graphql.types')] | None


@strawberry_django.type(models.ChangeObject, fields='__all__', filters=filters.ChangeObjectFilter, pagination=True)
class ChangeObjectType(NetBoxObjectType):
    change: Annotated['ChangeType', strawberry.lazy(TYPES)] | None
    object_type: Annotated['ContentTypeType', strawberry.lazy('netbox.graphql.types')] | None


@strawberry_django.type(models.EvidenceValidator, fields='__all__', filters=filters.EvidenceValidatorFilter,
                        pagination=True)
class EvidenceValidatorType(NetBoxObjectType):
    pass


@strawberry_django.type(models.ChoiceList, fields='__all__', filters=filters.ChoiceListFilter, pagination=True)
class ChoiceListType(NetBoxObjectType):
    items: list[Annotated['ChoiceListItemType', strawberry.lazy(TYPES)]]
    questions: list[Annotated['TemplateQuestionType', strawberry.lazy(TYPES)]]


@strawberry_django.type(models.ChoiceListItem, fields='__all__', filters=filters.ChoiceListItemFilter, pagination=True)
class ChoiceListItemType(NetBoxObjectType):
    choice_list: Annotated['ChoiceListType', strawberry.lazy(TYPES)] | None


@strawberry_django.type(models.TemplateQuestion, fields='__all__', filters=filters.TemplateQuestionFilter,
                        pagination=True)
class TemplateQuestionType(NetBoxObjectType):
    template: Annotated['ChangeTemplateType', strawberry.lazy(TYPES)] | None
    choice_list: Annotated['ChoiceListType', strawberry.lazy(TYPES)] | None


@strawberry_django.type(models.Supplier, fields='__all__', filters=filters.SupplierFilter, pagination=True)
class SupplierType(NetBoxObjectType):
    pass


@strawberry_django.type(models.Application, fields='__all__', filters=filters.ApplicationFilter, pagination=True)
class ApplicationType(NetBoxObjectType):
    tenant: Annotated['TenantType', strawberry.lazy('tenancy.graphql.types')] | None
    supplier_type: Annotated['ContentTypeType', strawberry.lazy('netbox.graphql.types')] | None
    installations: list[Annotated['ApplicationInstallationType', strawberry.lazy(TYPES)]]


@strawberry_django.type(models.ApplicationInstallation, fields='__all__', filters=filters.ApplicationInstallationFilter,
                        pagination=True)
class ApplicationInstallationType(NetBoxObjectType):
    application: Annotated['ApplicationType', strawberry.lazy(TYPES)] | None
    virtual_machine: Annotated['VirtualMachineType', strawberry.lazy('virtualization.graphql.types')] | None
    change: Annotated['ChangeType', strawberry.lazy(TYPES)] | None
