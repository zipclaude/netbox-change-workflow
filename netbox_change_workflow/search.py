# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from netbox.search import SearchIndex

from .models import (
    Application,
    Change,
    ChangeTemplate,
    ChecklistTemplateItem,
    ChoiceList,
    EvidenceValidator,
    Supplier,
    TemplateQuestion,
)


class ChangeIndex(SearchIndex):
    model = Change
    fields = (
        ('title', 100),
        ('ticket', 300),
        ('description', 500),
        ('closure_summary', 2000),
        ('comments', 5000),
    )
    display_attrs = ('status', 'template', 'tenant')


class ChangeTemplateIndex(SearchIndex):
    model = ChangeTemplate
    fields = (
        ('name', 100),
        ('description', 500),
    )


class ChecklistTemplateItemIndex(SearchIndex):
    model = ChecklistTemplateItem
    fields = (
        ('title', 100),
        ('code', 300),
        ('instructions', 500),
    )
    display_attrs = ('template', 'phase', 'performer')


class TemplateQuestionIndex(SearchIndex):
    model = TemplateQuestion
    fields = (
        ('label', 100),
        ('code', 300),
        ('help_text', 500),
    )
    display_attrs = ('template', 'section', 'type')


class ChoiceListIndex(SearchIndex):
    model = ChoiceList
    fields = (
        ('name', 100),
        ('description', 500),
    )


class EvidenceValidatorIndex(SearchIndex):
    model = EvidenceValidator
    fields = (
        ('name', 100),
        ('description', 500),
    )


class SupplierIndex(SearchIndex):
    model = Supplier
    fields = (
        ('name', 100),
        ('description', 500),
        ('comments', 5000),
    )


class ApplicationIndex(SearchIndex):
    model = Application
    fields = (
        ('name', 100),
        ('supplier_name', 300),
        ('description', 500),
        ('comments', 5000),
    )
    display_attrs = ('supplier_name', 'tenant')


indexes = [ChangeIndex, ChangeTemplateIndex, ChecklistTemplateItemIndex, TemplateQuestionIndex, ChoiceListIndex,
           EvidenceValidatorIndex, ApplicationIndex, SupplierIndex]
