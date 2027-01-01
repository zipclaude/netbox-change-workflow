# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from django.core.exceptions import PermissionDenied, ValidationError
from rest_framework import status
from rest_framework.decorators import action
from rest_framework.exceptions import PermissionDenied as APIPermissionDenied
from rest_framework.exceptions import ValidationError as APIValidationError
from rest_framework.response import Response

from netbox.api.authentication import TokenPermissions
from netbox.api.viewsets import NetBoxModelViewSet, NetBoxReadOnlyModelViewSet

from .. import filtersets, vm_disks, workflow
from ..branching import MainSchemaMixin, get_branch
from ..models import (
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
from ..roles import REQUESTER, in_role
from . import serializers


class WorkflowActionPermission(TokenPermissions):
    """
    Workflow actions are authorized by the state machine (approve/execute/verify object
    permissions). At the API layer require only that the user can view the object,
    instead of the "add" permission a POST maps to; token write ability is still enforced.
    """
    perms_map = {
        **TokenPermissions.perms_map,
        'POST': ['%(app_label)s.view_%(model_name)s'],
    }


class WorkflowActionsMixin:
    """
    NetBox restricts a viewset queryset by the action mapped to the HTTP method ("add" for
    POST). For workflow actions restrict it to viewable objects instead.
    """
    workflow_actions = ()

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)
        if self.action in self.workflow_actions and request.user.is_authenticated:
            self.queryset = type(self).queryset.restrict(request.user, 'view')


def _call(func, *args, **kwargs):
    try:
        return func(*args, **kwargs)
    except PermissionDenied as exc:
        raise APIPermissionDenied(str(exc))
    except ValidationError as exc:
        raise APIValidationError(exc.messages)


class ChangeTemplateViewSet(MainSchemaMixin, NetBoxModelViewSet):
    queryset = ChangeTemplate.objects.all()
    serializer_class = serializers.ChangeTemplateSerializer
    filterset_class = filtersets.ChangeTemplateFilterSet


class ChecklistTemplateItemViewSet(MainSchemaMixin, NetBoxModelViewSet):
    queryset = ChecklistTemplateItem.objects.select_related('template')
    serializer_class = serializers.ChecklistTemplateItemSerializer
    filterset_class = filtersets.ChecklistTemplateItemFilterSet


class ChangeViewSet(MainSchemaMixin, WorkflowActionsMixin, NetBoxModelViewSet):
    workflow_actions = ('transition', 'branch', 'create_disks')
    queryset = Change.objects.select_related('template', 'tenant', 'requester', 'assignee')
    serializer_class = serializers.ChangeSerializer
    filterset_class = filtersets.ChangeFilterSet

    def perform_create(self, serializer):
        if not in_role(self.request.user, REQUESTER):
            raise APIPermissionDenied('Only the requester groups may open a change.')
        super().perform_create(serializer)

    def perform_update(self, serializer):
        if serializer.instance.is_final:
            raise APIValidationError('A change in a final state cannot be modified.')
        super().perform_update(serializer)

    @action(detail=True, methods=['post'], permission_classes=[WorkflowActionPermission])
    def transition(self, request, pk=None):
        """Apply a workflow transition: {"transition": "...", "comment": "...", ...}."""
        change = self.get_object()
        data = serializers.TransitionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        params = dict(data.validated_data)
        name = params.pop('transition')
        comment = params.pop('comment')
        change = _call(workflow.transition, change, name, request.user, comment=comment, **params)
        return Response(self.get_serializer(change).data)


    @action(detail=True, methods=['post'], url_path='branch', permission_classes=[WorkflowActionPermission])
    def branch(self, request, pk=None):
        """Create, link or unlink the branch: {"action": "create|link|unlink", "branch": <id for link>}."""
        change = self.get_object()
        data = serializers.BranchActionSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        target = get_branch(data.validated_data.get('branch')) if data.validated_data['action'] == 'link' else None
        change = _call(workflow.set_branch, change, request.user, data.validated_data['action'], target)
        return Response(self.get_serializer(change).data)


    @action(detail=True, methods=['post'], url_path='create-disks', permission_classes=[WorkflowActionPermission])
    def create_disks(self, request, pk=None):
        """Create the disks of a VM in the change branch from the request: {"virtual_machine": <id>}."""
        change = self.get_object()
        data = serializers.CreateDisksSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        created, skipped = _call(vm_disks.create_disks, change, request.user, data.validated_data['virtual_machine'])
        return Response({'created': created, 'skipped': skipped})


class ChecklistItemViewSet(MainSchemaMixin, WorkflowActionsMixin, NetBoxReadOnlyModelViewSet):
    workflow_actions = ('set_status',)
    queryset = ChecklistItem.objects.select_related('change', 'done_by')
    serializer_class = serializers.ChecklistItemSerializer
    filterset_class = filtersets.ChecklistItemFilterSet

    @action(detail=True, methods=['post'], url_path='set-status', permission_classes=[WorkflowActionPermission])
    def set_status(self, request, pk=None):
        """
        Set the item state: {"status": "done|na|failed|deferred|todo", "evidence": "...",
        "na_reason": "...", "deferred_until": "YYYY-MM-DD"}.
        """
        item = self.get_object()
        data = serializers.ChecklistItemUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        item = _call(workflow.update_checklist_item, item, request.user, **data.validated_data)
        return Response(self.get_serializer(item).data, status=status.HTTP_200_OK)


class ApprovalViewSet(MainSchemaMixin, NetBoxReadOnlyModelViewSet):
    queryset = Approval.objects.select_related('change', 'approver')
    serializer_class = serializers.ApprovalSerializer
    filterset_class = filtersets.ApprovalFilterSet


class ChangeObjectViewSet(MainSchemaMixin, NetBoxModelViewSet):
    queryset = ChangeObject.objects.select_related('change', 'object_type')
    serializer_class = serializers.ChangeObjectSerializer
    filterset_class = filtersets.ChangeObjectFilterSet

    def perform_destroy(self, instance):
        if instance.change.is_final:
            raise APIValidationError('Objects of a change in a final state cannot be unlinked.')
        super().perform_destroy(instance)


class EvidenceValidatorViewSet(MainSchemaMixin, NetBoxModelViewSet):
    queryset = EvidenceValidator.objects.all()
    serializer_class = serializers.EvidenceValidatorSerializer
    filterset_class = filtersets.EvidenceValidatorFilterSet


class ChoiceListViewSet(MainSchemaMixin, NetBoxModelViewSet):
    queryset = ChoiceList.objects.all()
    serializer_class = serializers.ChoiceListSerializer
    filterset_class = filtersets.ChoiceListFilterSet


class ChoiceListItemViewSet(MainSchemaMixin, NetBoxModelViewSet):
    queryset = ChoiceListItem.objects.select_related('choice_list')
    serializer_class = serializers.ChoiceListItemSerializer
    filterset_class = filtersets.ChoiceListItemFilterSet


class TemplateQuestionViewSet(MainSchemaMixin, NetBoxModelViewSet):
    queryset = TemplateQuestion.objects.select_related('template', 'choice_list')
    serializer_class = serializers.TemplateQuestionSerializer
    filterset_class = filtersets.TemplateQuestionFilterSet


class SupplierViewSet(MainSchemaMixin, NetBoxModelViewSet):
    queryset = Supplier.objects.all()
    serializer_class = serializers.SupplierSerializer
    filterset_class = filtersets.SupplierFilterSet


class ApplicationViewSet(MainSchemaMixin, NetBoxModelViewSet):
    queryset = Application.objects.select_related('tenant', 'supplier_type')
    serializer_class = serializers.ApplicationSerializer
    filterset_class = filtersets.ApplicationFilterSet


class ApplicationInstallationViewSet(MainSchemaMixin, NetBoxModelViewSet):
    queryset = ApplicationInstallation.objects.select_related('application', 'virtual_machine', 'change')
    serializer_class = serializers.ApplicationInstallationSerializer
    filterset_class = filtersets.ApplicationInstallationFilterSet
