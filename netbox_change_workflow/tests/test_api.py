# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""REST and GraphQL API of the configuration models, with NetBox's standard API test cases."""
from utilities.testing import APIViewTestCases

from netbox_change_workflow.graphql.types import (
    ChangeTemplateType,
    ChoiceListItemType,
    ChoiceListType,
    EvidenceValidatorType,
)
from netbox_change_workflow.models import ChangeTemplate, ChoiceList, ChoiceListItem, EvidenceValidator

NAMESPACE = 'plugins-api:netbox_change_workflow'


class ChangeTemplateAPITest(APIViewTestCases.APIViewTestCase):
    model = ChangeTemplate
    view_namespace = NAMESPACE
    type_class = ChangeTemplateType
    graphql_base_name = 'change_template'
    brief_fields = ['change_type', 'display', 'id', 'name', 'url']
    create_data = [
        {'name': 'Template 4', 'change_type': 'normal'},
        {'name': 'Template 5', 'change_type': 'standard'},
        {'name': 'Template 6', 'change_type': 'emergency', 'description': 'Urgent fixes'},
    ]
    bulk_update_data = {'description': 'Updated'}
    bulk_update_invalid_data = {'name': ''}

    @classmethod
    def setUpTestData(cls):
        ChangeTemplate.objects.bulk_create(
            [ChangeTemplate(name=f'Template {i}', change_type='normal') for i in range(1, 4)]
        )


class ChoiceListAPITest(APIViewTestCases.APIViewTestCase):
    model = ChoiceList
    view_namespace = NAMESPACE
    type_class = ChoiceListType
    graphql_base_name = 'choice_list'
    brief_fields = ['display', 'id', 'name', 'url']
    create_data = [
        {'name': 'List 4'},
        {'name': 'List 5'},
        {'name': 'List 6', 'description': 'Sixth'},
    ]
    bulk_update_data = {'description': 'Updated'}
    bulk_update_invalid_data = {'name': ''}

    @classmethod
    def setUpTestData(cls):
        ChoiceList.objects.bulk_create([ChoiceList(name=f'List {i}') for i in range(1, 4)])


class EvidenceValidatorAPITest(APIViewTestCases.APIViewTestCase):
    model = EvidenceValidator
    view_namespace = NAMESPACE
    type_class = EvidenceValidatorType
    graphql_base_name = 'evidence_validator'
    brief_fields = ['display', 'id', 'name', 'url']
    create_data = [
        {'name': 'v4', 'pattern': r'\d+'},
        {'name': 'v5', 'pattern': '[a-z]+', 'examples': 'abc'},
        {'name': 'v6', 'pattern': 'x', 'message': 'Only x'},
    ]
    bulk_update_data = {'description': 'Updated'}
    bulk_update_invalid_data = {'pattern': '('}

    @classmethod
    def setUpTestData(cls):
        EvidenceValidator.objects.bulk_create([EvidenceValidator(name=f'v{i}', pattern='.*') for i in range(1, 4)])


class ChoiceListItemAPITest(APIViewTestCases.APIViewTestCase):
    model = ChoiceListItem
    view_namespace = NAMESPACE
    type_class = ChoiceListItemType
    graphql_base_name = 'choice_list_item'
    brief_fields = ['display', 'id', 'url', 'value']
    bulk_update_data = {'comment': 'Updated'}
    bulk_update_invalid_data = {'value': ''}

    @classmethod
    def setUpTestData(cls):
        lists = ChoiceList.objects.bulk_create([ChoiceList(name='Colours'), ChoiceList(name='Sizes')])
        ChoiceListItem.objects.bulk_create([
            ChoiceListItem(choice_list=lists[0], value=v, position=i) for i, v in enumerate(('Red', 'Green', 'Blue'))
        ])
        cls.create_data = [
            {'choice_list': lists[1].pk, 'value': 'Small'},
            {'choice_list': lists[1].pk, 'value': 'Medium'},
            {'choice_list': lists[1].pk, 'value': 'Large', 'comment': 'XL included'},
        ]
