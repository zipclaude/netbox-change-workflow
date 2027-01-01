# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

import strawberry

from ..choices import (
    ApprovalDecisionChoices,
    BindingChoices,
    ChangeObjectRoleChoices,
    ChangeOutcomeChoices,
    ChangeStatusChoices,
    ChangeTypeChoices,
    ChecklistItemStatusChoices,
    LevelChoices,
    PerformerChoices,
    QuestionFilledByChoices,
    QuestionTargetChoices,
    QuestionTypeChoices,
    RequirementChoices,
)

__all__ = (
    'ApprovalDecisionEnum',
    'BindingEnum',
    'ChangeObjectRoleEnum',
    'ChangeOutcomeEnum',
    'ChangeStatusEnum',
    'ChangeTypeEnum',
    'ChecklistItemStatusEnum',
    'LevelEnum',
    'PerformerEnum',
    'QuestionFilledByEnum',
    'QuestionTargetEnum',
    'QuestionTypeEnum',
    'RequirementEnum',
)

def _enum(choices, name, prefix):
    """GraphQL enum of a choice set, named after the plugin so it cannot clash with other enums in the schema."""
    return strawberry.enum(choices.as_enum(name=f'ChangeWorkflow{name}', prefix=prefix))


ApprovalDecisionEnum = _enum(ApprovalDecisionChoices, 'ApprovalDecisionEnum', 'decision')
BindingEnum = _enum(BindingChoices, 'BindingEnum', 'binding')
ChangeObjectRoleEnum = _enum(ChangeObjectRoleChoices, 'ChangeObjectRoleEnum', 'role')
ChangeOutcomeEnum = _enum(ChangeOutcomeChoices, 'ChangeOutcomeEnum', 'outcome')
ChangeStatusEnum = _enum(ChangeStatusChoices, 'ChangeStatusEnum', 'status')
ChangeTypeEnum = _enum(ChangeTypeChoices, 'ChangeTypeEnum', 'type')
ChecklistItemStatusEnum = _enum(ChecklistItemStatusChoices, 'ChecklistItemStatusEnum', 'status')
LevelEnum = _enum(LevelChoices, 'LevelEnum', 'level')
PerformerEnum = _enum(PerformerChoices, 'PerformerEnum', 'performer')
QuestionFilledByEnum = _enum(QuestionFilledByChoices, 'QuestionFilledByEnum', 'filled_by')
QuestionTargetEnum = _enum(QuestionTargetChoices, 'QuestionTargetEnum', 'target')
QuestionTypeEnum = _enum(QuestionTypeChoices, 'QuestionTypeEnum', 'type')
RequirementEnum = _enum(RequirementChoices, 'RequirementEnum', 'requirement')
