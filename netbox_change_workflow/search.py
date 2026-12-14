# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from netbox.search import SearchIndex

from .models import Change, ChangeTemplate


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


indexes = [ChangeIndex, ChangeTemplateIndex]
