# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError as DjangoValidationError
from rest_framework import serializers

from core.models import ObjectType
from netbox.api.fields import ChoiceField, ContentTypeField
from netbox.api.gfk_fields import GFKSerializerField
from netbox.api.serializers import NetBoxModelSerializer
from tenancy.api.serializers import TenantSerializer
from tenancy.models import Tenant
from users.api.serializers_.users import UserSerializer
from virtualization.api.serializers import VirtualMachineSerializer

from .. import answers as answer_logic
from ..applications import supplier_model
from ..choices import (
    ApprovalDecisionChoices,
    BindingChoices,
    ChangeObjectRoleChoices,
    ChangeOutcomeChoices,
    ChangeStatusChoices,
    ChangeTypeChoices,
    ChecklistItemStatusChoices,
    ImpactChoices,
    LevelChoices,
    PerformerChoices,
    QuestionFilledByChoices,
    QuestionTargetChoices,
    QuestionTypeChoices,
    RequirementChoices,
)
from ..constants import LINKABLE_MODELS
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


class ChangeTemplateSerializer(NetBoxModelSerializer):
    change_type = ChoiceField(choices=ChangeTypeChoices, required=False)

    class Meta:
        model = ChangeTemplate
        fields = ('id', 'url', 'display_url', 'display', 'name', 'change_type', 'description', 'title_template',
                  'is_active', 'default_impact_analysis', 'default_implementation_plan',
                  'default_rollback_plan', 'comments', 'tags', 'custom_fields', 'created', 'last_updated')
        brief_fields = ('id', 'url', 'display', 'name', 'change_type')


class ChecklistTemplateItemSerializer(NetBoxModelSerializer):
    template = ChangeTemplateSerializer(nested=True)
    performer = ChoiceField(choices=PerformerChoices, required=False)
    requirement = ChoiceField(choices=RequirementChoices, required=False)
    binding = ChoiceField(choices=BindingChoices, required=False)

    class Meta:
        model = ChecklistTemplateItem
        fields = ('id', 'url', 'display_url', 'display', 'template', 'phase', 'code', 'title', 'instructions',
                  'evidence_required', 'evidence_hint', 'evidence_validator', 'na_when', 'requirement', 'binding',
                  'depends_on', 'performer', 'position', 'tags',
                  'custom_fields',
                  'created', 'last_updated')
        brief_fields = ('id', 'url', 'display', 'code', 'title')


class ChangeSerializer(NetBoxModelSerializer):
    number = serializers.CharField(read_only=True)
    title = serializers.CharField(max_length=200, required=False, allow_blank=True,
                                  help_text='Generated from the answers when empty and the template has a title template')
    template = ChangeTemplateSerializer(nested=True)
    change_type = ChoiceField(choices=ChangeTypeChoices, read_only=True)
    status = ChoiceField(choices=ChangeStatusChoices, read_only=True)
    outcome = ChoiceField(choices=ChangeOutcomeChoices, read_only=True)
    urgency = ChoiceField(choices=LevelChoices, required=False)
    impact = ChoiceField(choices=ImpactChoices, required=False)
    priority = serializers.IntegerField(read_only=True)
    requester = UserSerializer(nested=True, read_only=True)
    assignee = UserSerializer(nested=True, required=False, allow_null=True)
    tenant = TenantSerializer(nested=True, required=False, allow_null=True)

    class Meta:
        model = Change
        fields = ('id', 'url', 'display_url', 'display', 'number', 'template', 'change_type', 'title', 'status',
                  'requester', 'assignee', 'tenant', 'ticket', 'urgency', 'impact', 'priority', 'planned_start',
                  'planned_end', 'answers', 'branch_pk', 'branch_name', 'merged_branches', 'description', 'impact_analysis', 'implementation_plan', 'rollback_plan', 'closure_summary', 'outcome', 'comments', 'tags',
                  'custom_fields', 'created', 'last_updated')
        read_only_fields = ('closure_summary', 'branch_pk', 'branch_name', 'merged_branches')
        brief_fields = ('id', 'url', 'display', 'number', 'title', 'status')

    def validate(self, data):
        if self.instance is None:
            data['requester'] = self.context['request'].user
            data['change_type'] = data['template'].change_type
        elif 'template' in data and data['template'] != self.instance.template:
            raise serializers.ValidationError({'template': 'The template cannot be changed.'})
        template = data.get('template') or self.instance.template
        if 'answers' in data:
            if self.instance is not None and self.instance.status not in Change.ANSWERS_EDITABLE:
                raise serializers.ValidationError({'answers': 'Answers can be changed only until approval.'})
            try:
                data['answers'] = answer_logic.validate(
                    template, data['answers'], stored=self.instance.answers if self.instance else None)
            except DjangoValidationError as exc:
                raise serializers.ValidationError({'answers': exc.message_dict if hasattr(exc, 'error_dict')
                                                   else exc.messages})
            for q in template.questions.filter(target__in=QuestionTargetChoices.CHANGE_FIELDS):
                value = data['answers'].get(q.code)
                if q.target == QuestionTargetChoices.TENANT:
                    data['tenant'] = Tenant.objects.filter(pk=value['id']).first() if value else None
                elif value is not None:
                    data[q.target] = str(value)[:50] if q.target == QuestionTargetChoices.TICKET else value
        if not (data.get('title') or (self.instance and self.instance.title)) and template.title_template:
            data['title'] = answer_logic.render_title(template, data.get('answers') or {})
        if self.instance is None and not (data.get('title') or '').strip():
            raise serializers.ValidationError({'title': 'A title is required.'})
        return super().validate(data)

    def create(self, validated_data):
        instance = super().create(validated_data)
        answer_logic.link_answered_objects(instance)
        return instance

    def update(self, instance, validated_data):
        instance = super().update(instance, validated_data)
        answer_logic.link_answered_objects(instance)
        return instance


class ChecklistItemSerializer(NetBoxModelSerializer):
    change = ChangeSerializer(nested=True, read_only=True)
    performer = ChoiceField(choices=PerformerChoices, read_only=True)
    requirement = ChoiceField(choices=RequirementChoices, read_only=True)
    binding = ChoiceField(choices=BindingChoices, read_only=True)
    status = ChoiceField(choices=ChecklistItemStatusChoices, read_only=True)
    done_by = UserSerializer(nested=True, read_only=True)

    class Meta:
        model = ChecklistItem
        fields = ('id', 'url', 'display', 'change', 'phase', 'code', 'title', 'instructions', 'evidence_required',
                  'evidence_hint', 'evidence_validator', 'na_when', 'auto_na', 'requirement', 'binding',
                  'depends_on', 'performer', 'position', 'status', 'done_by', 'done_at', 'evidence', 'na_reason',
                  'deferred_until', 'created',
                  'last_updated')
        read_only_fields = fields
        brief_fields = ('id', 'url', 'display', 'code', 'title', 'status')


class ApprovalSerializer(NetBoxModelSerializer):
    change = ChangeSerializer(nested=True, read_only=True)
    approver = UserSerializer(nested=True, read_only=True)
    decision = ChoiceField(choices=ApprovalDecisionChoices, read_only=True)

    class Meta:
        model = Approval
        fields = ('id', 'url', 'display', 'change', 'approver', 'decision', 'comment', 'created')
        read_only_fields = fields
        brief_fields = ('id', 'url', 'display', 'decision')


class ChangeObjectSerializer(NetBoxModelSerializer):
    change = ChangeSerializer(nested=True)
    object_type = ContentTypeField(
        queryset=ObjectType.objects.filter(
            app_label__in={a for a, _m in LINKABLE_MODELS.values()},
            model__in={m for _a, m in LINKABLE_MODELS.values()},
        )
    )
    object = GFKSerializerField(read_only=True)
    object_repr = serializers.CharField(read_only=True)
    role = ChoiceField(choices=ChangeObjectRoleChoices, required=False)

    class Meta:
        model = ChangeObject
        fields = ('id', 'url', 'display', 'change', 'object_type', 'object_id', 'object', 'object_repr', 'role',
                  'tags', 'custom_fields', 'created', 'last_updated')
        brief_fields = ('id', 'url', 'display', 'object_type', 'object_id', 'role')

    def validate(self, data):
        data = super().validate(data)
        ot = data.get('object_type') or self.instance.object_type
        if (ot.app_label, ot.model) not in LINKABLE_MODELS.values():
            raise serializers.ValidationError({'object_type': 'This object type cannot be linked to a change.'})
        return data


class TransitionSerializer(serializers.Serializer):
    transition = serializers.CharField()
    comment = serializers.CharField(required=False, allow_blank=True, default='')
    outcome = serializers.CharField(required=False, allow_blank=True, default='')
    closure_summary = serializers.CharField(required=False, allow_blank=True, default='')


class BranchActionSerializer(serializers.Serializer):
    action = serializers.ChoiceField(choices=('create', 'link', 'unlink'))
    branch = serializers.IntegerField(required=False, help_text='Branch ID, for "link"')


class CreateDisksSerializer(serializers.Serializer):
    virtual_machine = serializers.IntegerField(help_text='VM ID inside the change branch')


class ChecklistItemUpdateSerializer(serializers.Serializer):
    status = serializers.ChoiceField(choices=ChecklistItemStatusChoices.values())
    evidence = serializers.CharField(required=False, allow_blank=True, default='')
    na_reason = serializers.CharField(required=False, allow_blank=True, default='')
    deferred_until = serializers.DateField(required=False, allow_null=True, default=None)


class EvidenceValidatorSerializer(NetBoxModelSerializer):
    class Meta:
        model = EvidenceValidator
        fields = ('id', 'url', 'display_url', 'display', 'name', 'description', 'pattern', 'message', 'examples',
                  'tags', 'custom_fields', 'created', 'last_updated')
        brief_fields = ('id', 'url', 'display', 'name')


class ChoiceListSerializer(NetBoxModelSerializer):
    class Meta:
        model = ChoiceList
        fields = ('id', 'url', 'display_url', 'display', 'name', 'description', 'tags', 'custom_fields', 'created',
                  'last_updated')
        brief_fields = ('id', 'url', 'display', 'name')


class ChoiceListItemSerializer(NetBoxModelSerializer):
    choice_list = ChoiceListSerializer(nested=True)

    class Meta:
        model = ChoiceListItem
        fields = ('id', 'url', 'display', 'choice_list', 'value', 'comment', 'is_active', 'position', 'tags',
                  'custom_fields', 'created', 'last_updated')
        brief_fields = ('id', 'url', 'display', 'value')


class TemplateQuestionSerializer(NetBoxModelSerializer):
    template = ChangeTemplateSerializer(nested=True)
    type = ChoiceField(choices=QuestionTypeChoices)
    choice_list = ChoiceListSerializer(nested=True, required=False, allow_null=True)
    target = ChoiceField(choices=QuestionTargetChoices, required=False, allow_blank=True)
    filled_by = ChoiceField(choices=QuestionFilledByChoices, required=False)

    class Meta:
        model = TemplateQuestion
        fields = ('id', 'url', 'display', 'template', 'section', 'code', 'label', 'help_text', 'filled_by', 'type',
                  'choice_list', 'choices', 'object_filter', 'table', 'required', 'default', 'condition', 'target', 'position', 'tags', 'custom_fields',
                  'created', 'last_updated')
        brief_fields = ('id', 'url', 'display', 'code', 'label')


class SupplierSerializer(NetBoxModelSerializer):
    class Meta:
        model = Supplier
        fields = ('id', 'url', 'display_url', 'display', 'name', 'description', 'comments', 'tags', 'custom_fields',
                  'created', 'last_updated')
        brief_fields = ('id', 'url', 'display', 'name', 'description')


class ApplicationSerializer(NetBoxModelSerializer):
    tenant = TenantSerializer(nested=True, required=False, allow_null=True)
    supplier_type = ContentTypeField(read_only=True)
    supplier_id = serializers.IntegerField(
        required=False, allow_null=True, help_text='ID in the supplier table in use (see "supplier_type")')
    supplier_name = serializers.CharField(read_only=True)

    class Meta:
        model = Application
        fields = ('id', 'url', 'display_url', 'display', 'name', 'description', 'supplier_type', 'supplier_id',
                  'supplier_name', 'tenant', 'support_channel', 'support_end', 'update_channel', 'internal_contact',
                  'is_active', 'comments', 'tags', 'custom_fields', 'created', 'last_updated')
        brief_fields = ('id', 'url', 'display', 'name', 'description')

    def validate(self, data):
        if 'supplier_id' in data:
            pk, model = data['supplier_id'], supplier_model()
            if pk is not None and not model.objects.filter(pk=pk).exists():
                raise serializers.ValidationError({'supplier_id': f'Not found in {model._meta.label}.'})
            data['supplier_type'] = ContentType.objects.get_for_model(model) if pk is not None else None
        return super().validate(data)


class ApplicationInstallationSerializer(NetBoxModelSerializer):
    application = ApplicationSerializer(nested=True)
    virtual_machine = VirtualMachineSerializer(nested=True)
    change = ChangeSerializer(nested=True, read_only=True)

    class Meta:
        model = ApplicationInstallation
        fields = ('id', 'url', 'display', 'application', 'virtual_machine', 'change', 'tags', 'custom_fields',
                  'created', 'last_updated')
        brief_fields = ('id', 'url', 'display', 'application', 'virtual_machine')
