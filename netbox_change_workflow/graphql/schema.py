# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

import strawberry
import strawberry_django

from .types import (
    ApplicationInstallationType,
    ApplicationType,
    ApprovalType,
    ChangeObjectType,
    ChangeTemplateType,
    ChangeType,
    ChecklistItemType,
    ChecklistTemplateItemType,
    ChoiceListItemType,
    ChoiceListType,
    EvidenceValidatorType,
    SupplierType,
    TemplateQuestionType,
)


@strawberry.type(name='Query')
class ChangeWorkflowQuery:
    change_template: ChangeTemplateType = strawberry_django.field()
    change_template_list: list[ChangeTemplateType] = strawberry_django.field()

    checklist_template_item: ChecklistTemplateItemType = strawberry_django.field()
    checklist_template_item_list: list[ChecklistTemplateItemType] = strawberry_django.field()

    change: ChangeType = strawberry_django.field()
    change_list: list[ChangeType] = strawberry_django.field()

    checklist_item: ChecklistItemType = strawberry_django.field()
    checklist_item_list: list[ChecklistItemType] = strawberry_django.field()

    approval: ApprovalType = strawberry_django.field()
    approval_list: list[ApprovalType] = strawberry_django.field()

    change_object: ChangeObjectType = strawberry_django.field()
    change_object_list: list[ChangeObjectType] = strawberry_django.field()

    evidence_validator: EvidenceValidatorType = strawberry_django.field()
    evidence_validator_list: list[EvidenceValidatorType] = strawberry_django.field()

    choice_list: ChoiceListType = strawberry_django.field()
    choice_list_list: list[ChoiceListType] = strawberry_django.field()

    choice_list_item: ChoiceListItemType = strawberry_django.field()
    choice_list_item_list: list[ChoiceListItemType] = strawberry_django.field()

    template_question: TemplateQuestionType = strawberry_django.field()
    template_question_list: list[TemplateQuestionType] = strawberry_django.field()

    application: ApplicationType = strawberry_django.field()
    application_list: list[ApplicationType] = strawberry_django.field()

    supplier: SupplierType = strawberry_django.field()
    supplier_list: list[SupplierType] = strawberry_django.field()

    application_installation: ApplicationInstallationType = strawberry_django.field()
    application_installation_list: list[ApplicationInstallationType] = strawberry_django.field()
