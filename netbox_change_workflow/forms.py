# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.utils.translation import gettext_lazy as _

from dcim.models import Device, Site
from ipam.models import VLAN, IPAddress, Prefix
from netbox.forms import NetBoxModelFilterSetForm, NetBoxModelForm
from tenancy.models import Tenant
from utilities.forms import BOOLEAN_WITH_BLANK_CHOICES
from utilities.forms.fields import (
    CommentField,
    DynamicModelChoiceField,
    DynamicModelMultipleChoiceField,
    TagFilterField,
)
from utilities.forms.rendering import FieldSet
from utilities.forms.utils import get_field_value
from utilities.forms.widgets import DateTimePicker
from virtualization.models import Cluster, VirtualMachine

from . import answers, secret_filter
from .answers import TENANT_CONTEXT
from .choices import (
    ChangeObjectRoleChoices,
    ChangeStatusChoices,
    ChangeTypeChoices,
    ImpactChoices,
    LevelChoices,
    PerformerChoices,
    QuestionTargetChoices,
    QuestionTypeChoices,
)
from .constants import LINKABLE_MODELS
from .models import (
    Change,
    ChangeObject,
    ChangeTemplate,
    ChecklistTemplateItem,
    ChoiceList,
    ChoiceListItem,
    TemplateQuestion,
)


class ChangeTemplateForm(NetBoxModelForm):
    comments = CommentField()

    fieldsets = (
        FieldSet('name', 'change_type', 'description', 'title_template', 'is_active', 'tags',
                 name=_('Change template')),
        FieldSet('default_impact_analysis', 'default_implementation_plan', 'default_rollback_plan',
                 name=_('Default texts')),
    )

    class Meta:
        model = ChangeTemplate
        fields = ('name', 'change_type', 'description', 'title_template', 'is_active', 'default_impact_analysis',
                  'default_implementation_plan', 'default_rollback_plan', 'comments', 'tags')


class ChecklistTemplateItemForm(NetBoxModelForm):
    template = DynamicModelChoiceField(label=_('Template'), queryset=ChangeTemplate.objects.all())

    fieldsets = (
        FieldSet('template', 'phase', 'code', 'title', 'position', name=_('Item')),
        FieldSet('instructions', 'performer', 'evidence_required', 'evidence_hint', 'evidence_validator', 'na_when',
                 'tags', name=_('Execution')),
    )

    class Meta:
        model = ChecklistTemplateItem
        fields = (
            'template', 'phase', 'code', 'title', 'position', 'instructions', 'performer', 'evidence_required',
            'evidence_hint', 'evidence_validator', 'na_when', 'tags',
        )


HTMX_RERENDER = {'hx-get': '.', 'hx-include': '#form_fields', 'hx-target': '#form_fields'}


class ChangeForm(NetBoxModelForm):
    """
    Change form. Once a template is chosen it shows the template questions, grouped by
    section; questions with a condition appear only when it holds. Fields referenced by a
    condition (and the template) re-render the form through NetBox's HTMX mechanism.
    """
    template = forms.ModelChoiceField(
        label=_('Template'),
        queryset=ChangeTemplate.objects.filter(is_active=True),
    )
    assignee = DynamicModelChoiceField(
        label=_('Assignee'),
        queryset=get_user_model().objects.filter(is_active=True),
        required=False,
    )
    tenant = DynamicModelChoiceField(label=_('Tenant'), queryset=Tenant.objects.all(), required=False,
        context=TENANT_CONTEXT)
    comments = CommentField()

    base_fieldsets = (
        ('change', _('Change'), ('template', 'title', 'tenant', 'ticket', 'assignee', 'tags')),
        ('schedule', _('Priority and schedule'), ('urgency', 'impact', 'planned_start', 'planned_end')),
        ('plans', _('Plans'), ('description', 'impact_analysis', 'implementation_plan', 'rollback_plan')),
    )

    class Meta:
        model = Change
        fields = (
            'template', 'title', 'tenant', 'ticket', 'assignee', 'urgency', 'impact', 'planned_start', 'planned_end',
            'description', 'impact_analysis', 'implementation_plan', 'rollback_plan', 'comments', 'tags',
        )
        help_texts = {
            'impact_analysis': _('Left empty, the template text is used'),
            'implementation_plan': _('Left empty, the template text is used'),
            'rollback_plan': _('Left empty, the template text is used'),
        }
        widgets = {
            'planned_start': DateTimePicker(),
            'planned_end': DateTimePicker(),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.questions = []
        self.answers = None
        if self.instance.pk:
            # The template (and so the checklist) is fixed once the change exists.
            self.fields['template'].disabled = True
            self.fields['template'].queryset = ChangeTemplate.objects.all()
        else:
            self.fields['template'].widget.attrs.update(HTMX_RERENDER)
        self.change_template = self.instance.template if self.instance.pk else self._chosen_template()
        sections = {}
        if self.change_template is not None:
            if self.change_template.title_template:
                self.fields['title'].required = False
                self.fields['title'].help_text = _('Left empty, it is generated from the answers')
            if not self.instance.pk or self.instance.status in Change.ANSWERS_EDITABLE:
                sections = self._add_questions()
        self.fieldsets = self._fieldsets(sections)

    def _chosen_template(self):
        pk = get_field_value(self, 'template')
        try:
            return ChangeTemplate.objects.filter(pk=int(pk)).first() if pk else None
        except (TypeError, ValueError):
            return None

    def _raw(self, question, stored):
        name = answers.field_name(question)
        if self.is_bound:
            if question.type == QuestionTypeChoices.MULTISELECT:
                return self.data.getlist(self.add_prefix(name)) if hasattr(self.data, 'getlist') else \
                    self.data.get(self.add_prefix(name))
            return self.data.get(self.add_prefix(name))
        if name in self.initial:
            return self.initial[name]
        return stored.get(question.code) if question.code in stored else (question.default or None)

    def _add_questions(self):
        questions = list(self.change_template.questions.select_related('choice_list'))
        stored = self.instance.answers or {}
        raw = {q.code: self._raw(q, stored) for q in questions}
        controls = answers.controlling_codes(questions)
        sections = {}
        for q in answers.visible(questions, raw):
            name = answers.field_name(q)
            field = answers.build_field(q, stored.get(q.code))
            if q.code in controls:
                field.widget.attrs.update(HTMX_RERENDER)
            self.fields[name] = field
            if q.type == QuestionTypeChoices.TABLE and not self.is_bound:
                # HTMX re-render: the rows come back in the query string as "<name>-<row>-<column>"
                if rows := answers.rows_from(self.initial, name):
                    self.initial[name] = rows
            if name not in self.initial:
                self.initial[name] = answers.initial_value(q, stored.get(q.code))
            sections.setdefault(q.section, []).append(name)
            self.questions.append(q)
        # A change field filled from an answer is not asked twice.
        for target in {q.target for q in questions if q.target in QuestionTargetChoices.CHANGE_FIELDS}:
            self.fields.pop(target, None)
        return sections

    def _fieldsets(self, sections):
        fieldsets = []
        for key, name, names in self.base_fieldsets:
            present = [n for n in names if n in self.fields]
            if present:
                fieldsets.append(FieldSet(*present, name=name))
            if key == 'change':
                fieldsets.extend(FieldSet(*fields, name=section) for section, fields in sections.items())
        return fieldsets

    def clean(self):
        super().clean()
        if self.change_template is None or not self.questions:
            return self.cleaned_data
        result = {}
        for q in self.questions:
            name = answers.field_name(q)
            if name not in self.cleaned_data:
                continue  # invalid: the field already carries the error
            value = answers.serialize(q, self.cleaned_data[name])
            if isinstance(value, str):
                try:
                    secret_filter.check(value)
                except forms.ValidationError as exc:
                    self.add_error(name, exc)
                    continue
            if value is not None:
                result[q.code] = value
        self.answers = result
        if not (self.cleaned_data.get('title') or '').strip() and self.change_template.title_template:
            self.cleaned_data['title'] = answers.render_title(self.change_template, result)
            self.instance.title = self.cleaned_data['title']
        return self.cleaned_data

    def save(self, *args, **kwargs):
        if not self.instance.pk:
            self.instance.change_type = self.cleaned_data['template'].change_type
        if self.answers is not None:
            self.instance.answers = self.answers
            answers.apply_targets(self.instance, self.answers)
        return super().save(*args, **kwargs)


class ChangeFilterForm(NetBoxModelFilterSetForm):
    model = Change
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
        FieldSet('status', 'change_type', 'urgency', 'impact', 'template_id', 'tenant_id', 'assignee_id',
                 'requester_id', name=_('Attributes')),
    )
    status = forms.MultipleChoiceField(label=_('Status'), choices=ChangeStatusChoices, required=False)
    urgency = forms.MultipleChoiceField(label=_('Urgency'), choices=LevelChoices, required=False)
    impact = forms.MultipleChoiceField(label=_('Impact'), choices=ImpactChoices, required=False)
    change_type = forms.MultipleChoiceField(label=_('Type'), choices=ChangeTypeChoices, required=False)
    template_id = DynamicModelMultipleChoiceField(
        label=_('Template'), queryset=ChangeTemplate.objects.all(), required=False
    )
    tenant_id = DynamicModelMultipleChoiceField(label=_('Tenant'), queryset=Tenant.objects.all(), required=False,
        context=TENANT_CONTEXT)
    assignee_id = DynamicModelMultipleChoiceField(
        label=_('Assignee'), queryset=get_user_model().objects.all(), required=False
    )
    requester_id = DynamicModelMultipleChoiceField(
        label=_('Requester'), queryset=get_user_model().objects.all(), required=False
    )
    tag = TagFilterField(model)


class ChangeTemplateFilterForm(NetBoxModelFilterSetForm):
    model = ChangeTemplate
    change_type = forms.MultipleChoiceField(label=_('Type'), choices=ChangeTypeChoices, required=False)
    tag = TagFilterField(model)


class ChecklistTemplateItemFilterForm(NetBoxModelFilterSetForm):
    model = ChecklistTemplateItem
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
        FieldSet('template_id', 'performer', 'evidence_required', name=_('Attributes')),
    )
    template_id = DynamicModelMultipleChoiceField(
        label=_('Template'), queryset=ChangeTemplate.objects.all(), required=False
    )
    performer = forms.MultipleChoiceField(label=_('Performer'), choices=PerformerChoices, required=False)
    evidence_required = forms.NullBooleanField(
        label=_('Evidence required'), required=False, widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    tag = TagFilterField(model)


class ChangeObjectFilterForm(NetBoxModelFilterSetForm):
    model = ChangeObject
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
        FieldSet('change_id', 'role', name=_('Attributes')),
    )
    change_id = DynamicModelMultipleChoiceField(label=_('Change'), queryset=Change.objects.all(), required=False)
    role = forms.MultipleChoiceField(label=_('Role'), choices=ChangeObjectRoleChoices, required=False)
    tag = TagFilterField(model)


class ChoiceListFilterForm(NetBoxModelFilterSetForm):
    model = ChoiceList
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
    )
    tag = TagFilterField(model)


class TemplateQuestionFilterForm(NetBoxModelFilterSetForm):
    model = TemplateQuestion
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
        FieldSet('template_id', 'type', 'target', 'choice_list_id', 'required', name=_('Attributes')),
    )
    template_id = DynamicModelMultipleChoiceField(
        label=_('Template'), queryset=ChangeTemplate.objects.all(), required=False
    )
    type = forms.MultipleChoiceField(label=_('Type'), choices=QuestionTypeChoices, required=False)
    target = forms.MultipleChoiceField(label=_('Change field'), choices=QuestionTargetChoices, required=False)
    choice_list_id = DynamicModelMultipleChoiceField(
        label=_('Choice list'), queryset=ChoiceList.objects.all(), required=False
    )
    required = forms.NullBooleanField(
        label=_('Required'), required=False, widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    tag = TagFilterField(model)


class ChangeObjectForm(NetBoxModelForm):
    """Link one NetBox object to a change: exactly one of the object fields must be set."""
    change = DynamicModelChoiceField(
        label=_('Change'),
        queryset=Change.objects.exclude(status__in=ChangeStatusChoices.FINAL),
        query_params={'status__n': list(ChangeStatusChoices.FINAL)},
    )

    virtual_machine = DynamicModelChoiceField(
        label=_('Virtual machine'), queryset=VirtualMachine.objects.all(), required=False, selector=True)
    device = DynamicModelChoiceField(label=_('Device'), queryset=Device.objects.all(), required=False, selector=True)
    tenant = DynamicModelChoiceField(label=_('Tenant'), queryset=Tenant.objects.all(), required=False,
        context=TENANT_CONTEXT)
    site = DynamicModelChoiceField(label=_('Site'), queryset=Site.objects.all(), required=False)
    cluster = DynamicModelChoiceField(label=_('Cluster'), queryset=Cluster.objects.all(), required=False)
    prefix = DynamicModelChoiceField(label=_('Prefix'), queryset=Prefix.objects.all(), required=False, selector=True)
    ip_address = DynamicModelChoiceField(
        label=_('IP address'), queryset=IPAddress.objects.all(), required=False, selector=True)
    vlan = DynamicModelChoiceField(label=_('VLAN'), queryset=VLAN.objects.all(), required=False, selector=True)

    fieldsets = (
        FieldSet('change', 'role', 'tags', name=_('Change')),
        FieldSet(*LINKABLE_MODELS, name=_('Object (choose one)')),
    )

    class Meta:
        model = ChangeObject
        fields = ('change', 'role', 'tags')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk and self.instance.object is not None:
            ot = self.instance.object_type
            for name, (app_label, model_name) in LINKABLE_MODELS.items():
                if (ot.app_label, ot.model) == (app_label, model_name):
                    self.initial[name] = self.instance.object_id

    def clean(self):
        super().clean()
        chosen = [(n, self.cleaned_data.get(n)) for n in LINKABLE_MODELS if self.cleaned_data.get(n)]
        if len(chosen) != 1:
            raise forms.ValidationError(_('Choose exactly one object.'))
        obj = chosen[0][1]
        self.instance.object_type = ContentType.objects.get_for_model(obj)
        self.instance.object_id = obj.pk
        return self.cleaned_data


class ChoiceListForm(NetBoxModelForm):
    fieldsets = (FieldSet('name', 'description', 'tags', name=_('Choice list')),)

    class Meta:
        model = ChoiceList
        fields = ('name', 'description', 'tags')


class ChoiceListItemForm(NetBoxModelForm):
    choice_list = DynamicModelChoiceField(label=_('Choice list'), queryset=ChoiceList.objects.all())

    fieldsets = (FieldSet('choice_list', 'value', 'comment', 'is_active', 'position', 'tags', name=_('Value')),)

    class Meta:
        model = ChoiceListItem
        fields = ('choice_list', 'value', 'comment', 'is_active', 'position', 'tags')


class TemplateQuestionForm(NetBoxModelForm):
    template = DynamicModelChoiceField(label=_('Template'), queryset=ChangeTemplate.objects.all())
    choice_list = DynamicModelChoiceField(label=_('Choice list'), queryset=ChoiceList.objects.all(), required=False)

    fieldsets = (
        FieldSet('template', 'section', 'code', 'label', 'help_text', 'position', name=_('Question')),
        FieldSet('type', 'choice_list', 'choices', 'table', 'required', 'default', 'condition', 'target', 'tags',
                 name=_('Answer')),
    )

    class Meta:
        model = TemplateQuestion
        fields = ('template', 'section', 'code', 'label', 'help_text', 'position', 'type', 'choice_list', 'choices',
                  'table', 'required', 'default', 'condition', 'target', 'tags')
