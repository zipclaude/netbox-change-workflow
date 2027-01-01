# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from django import forms
from django.contrib.auth import get_user_model
from django.contrib.contenttypes.models import ContentType
from django.utils.translation import gettext_lazy as _

from dcim.models import Device, Site
from ipam.models import VLAN, IPAddress, Prefix
from netbox.forms import (
    NetBoxModelBulkEditForm,
    NetBoxModelFilterSetForm,
    NetBoxModelForm,
    NetBoxModelImportForm,
)
from tenancy.models import Tenant
from utilities.forms import BOOLEAN_WITH_BLANK_CHOICES, add_blank_choice
from utilities.forms.fields import (
    CommentField,
    CSVChoiceField,
    CSVModelChoiceField,
    DynamicModelChoiceField,
    DynamicModelMultipleChoiceField,
    TagFilterField,
)
from utilities.forms.rendering import FieldSet
from utilities.forms.utils import get_field_value
from utilities.forms.widgets import BulkEditNullBooleanSelect, DatePicker, DateTimePicker
from virtualization.models import Cluster, VirtualMachine

from . import answers, applications, secret_filter, vm_resources
from .answers import TENANT_CONTEXT
from .choices import (
    BindingChoices,
    ChangeObjectRoleChoices,
    ChangeStatusChoices,
    ChangeTypeChoices,
    ImpactChoices,
    LevelChoices,
    PerformerChoices,
    QuestionFilledByChoices,
    QuestionTargetChoices,
    QuestionTypeChoices,
    RequirementChoices,
)
from .constants import LINKABLE_MODELS
from .models import (
    Application,
    ApplicationInstallation,
    Change,
    ChangeObject,
    ChangeTemplate,
    ChecklistTemplateItem,
    ChoiceList,
    ChoiceListItem,
    EvidenceValidator,
    Supplier,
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


class ValidatorChoiceMixin:
    """The evidence validator of an item chosen among those defined (database and configuration)."""

    def _validator_choices(self, required=False):
        from . import validators
        current = self.initial.get('evidence_validator') or getattr(self.instance, 'evidence_validator', '')
        names = validators.names()
        if current and current not in names:
            names.append(current)  # kept so the form shows what is stored; clean() reports it
        self.fields['evidence_validator'] = forms.ChoiceField(
            label=_('Evidence validator'), required=required, choices=[('', '---------')] + [(n, n) for n in names],
            help_text=_('Pattern the evidence must match (Changes → Evidence validators)'))


class ChecklistTemplateItemForm(ValidatorChoiceMixin, NetBoxModelForm):
    template = DynamicModelChoiceField(label=_('Template'), queryset=ChangeTemplate.objects.all())

    fieldsets = (
        FieldSet('template', 'phase', 'code', 'title', 'position', name=_('Item')),
        FieldSet('requirement', 'binding', 'depends_on', 'na_when', name=_('Rules')),
        FieldSet('instructions', 'performer', 'evidence_required', 'evidence_hint', 'evidence_validator', 'tags',
                 name=_('Execution')),
    )

    class Meta:
        model = ChecklistTemplateItem
        fields = (
            'template', 'phase', 'code', 'title', 'position', 'instructions', 'performer', 'evidence_required',
            'evidence_hint', 'evidence_validator', 'na_when', 'requirement', 'binding', 'depends_on', 'tags',
        )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._validator_choices()


HTMX_RERENDER = {'hx-get': '.', 'hx-include': '#form_fields', 'hx-target': '#form_fields'}


class QuestionFieldsMixin:
    """
    Form fields built from the template questions answered by one side (requester or
    executor), grouped by section; questions with a condition appear only when it holds.
    Fields referenced by a condition re-render the form through NetBox's HTMX mechanism.
    """

    def _raw(self, question, stored):
        name = answers.field_name(question)
        if question.type == QuestionTypeChoices.TABLE:
            source = self.data if self.is_bound else self.initial
            if rows := answers.rows_from(source, self.add_prefix(name) if self.is_bound else name):
                return rows
            return None if self.is_bound else stored.get(question.code)
        if question.type == QuestionTypeChoices.APPLICATIONS:
            if self.is_bound:
                return applications.posted(self.data, self.add_prefix(name))
            posted = applications.posted(self.initial, name)
            return stored.get(question.code) if posted is None else posted
        if self.is_bound:
            if question.type == QuestionTypeChoices.MULTISELECT:
                return self.data.getlist(self.add_prefix(name)) if hasattr(self.data, 'getlist') else \
                    self.data.get(self.add_prefix(name))
            return self.data.get(self.add_prefix(name))
        if name in self.initial:
            return self.initial[name]
        return stored.get(question.code) if question.code in stored else (question.default or None)

    def _add_questions(self, filled_by):
        """Add the visible questions of `filled_by`; return {section: [field names]}."""
        self.filled_by = filled_by
        questions = list(self.change_template.questions.select_related('choice_list'))
        stored = self.instance.answers or {}
        # The other side's answers are fixed here: their stored values drive the conditions.
        raw = {q.code: self._raw(q, stored) if q.filled_by == filled_by else stored.get(q.code) for q in questions}
        controls = answers.controlling_codes(questions)
        self.raw_answers = raw
        sections = {}
        for q in answers.visible(questions, raw, filled_by):
            name = answers.field_name(q)
            field = answers.build_field(q, stored.get(q.code), raw)
            if filled_by == QuestionFilledByChoices.EXECUTOR and q.required:
                # recorded a bit at a time, as the work goes on: checked at the verification
                field.required = False
                field.help_text = ' '.join(str(x) for x in (field.help_text, _('(needed before the verification)')) if x)
            if q.code in controls:
                field.widget.attrs.update(HTMX_RERENDER)
            self.fields[name] = field
            if q.type == QuestionTypeChoices.TABLE and not self.is_bound:
                # HTMX re-render: the rows come back in the query string as "<name>-<row>-<column>"
                if rows := answers.rows_from(self.initial, name):
                    self.initial[name] = rows
            if q.type == QuestionTypeChoices.APPLICATIONS:
                self.initial[name] = raw[q.code]
            if name not in self.initial:
                self.initial[name] = answers.initial_value(q, stored.get(q.code))
            sections.setdefault(q.section, []).append(name)
            self.questions.append(q)
        return sections

    def _clean_answers(self):
        """The answers of this side in the stored format, with the other side's answers kept."""
        result = {}
        for q in self.questions:
            name = answers.field_name(q)
            if name not in self.cleaned_data:
                continue  # invalid: the field already carries the error
            if q.type in QuestionTypeChoices.OBJECT_TYPES and (
                    error := answers.object_filter_error(q, self.cleaned_data[name], self.raw_answers)):
                self.add_error(name, error)
                continue
            value = answers.serialize(q, self.cleaned_data[name])
            if isinstance(value, str):
                try:
                    secret_filter.check(value)
                except forms.ValidationError as exc:
                    self.add_error(name, exc)
                    continue
            if value is not None:
                result[q.code] = value
        result = {**answers.other_answers(self.change_template, self.instance.answers, self.filled_by), **result}
        if not self.errors:
            for code, messages in vm_resources.request_errors(self.change_template, result).items():
                name = answers.FIELD_PREFIX + code
                for message in messages:
                    self.add_error(name if name in self.fields else None, message)
        return result


class ChangeForm(QuestionFieldsMixin, NetBoxModelForm):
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

    def _add_questions(self, filled_by=QuestionFilledByChoices.REQUESTER):
        sections = super()._add_questions(filled_by)
        # A change field filled from an answer is not asked twice.
        for target in set(self.change_template.questions.exclude(target='').values_list('target', flat=True)):
            if target in QuestionTargetChoices.CHANGE_FIELDS:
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
        result = self._clean_answers()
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
        created = not self.instance.pk
        instance = super().save(*args, **kwargs)
        answers.link_answered_objects(instance)
        if created and (source := getattr(self.instance, '_clone_source', None)):
            from extras.models import JournalEntry
            JournalEntry.objects.create(
                assigned_object=instance, created_by=instance.requester,
                comments=_('Cloned from {change} ({status}).').format(change=source,
                                                                       status=source.get_status_display()))
        return instance


class ExecutionDataForm(QuestionFieldsMixin, forms.ModelForm):
    """The executor's answers (execution data) of a change being executed."""

    class Meta:
        model = Change
        fields = ()

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.questions = []
        self.answers = None
        self.change_template = self.instance.template
        sections = self._add_questions(QuestionFilledByChoices.EXECUTOR)
        self.fieldsets = [FieldSet(*fields, name=section) for section, fields in sections.items()]

    def clean(self):
        super().clean()
        self.answers = self._clean_answers()
        return self.cleaned_data

    def save(self, *args, **kwargs):
        self.instance.answers = self.answers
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


class EvidenceValidatorFilterForm(NetBoxModelFilterSetForm):
    model = EvidenceValidator
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
    )
    tag = TagFilterField(model)


class ChoiceListFilterForm(NetBoxModelFilterSetForm):
    model = ChoiceList
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
    )
    tag = TagFilterField(model)


class ChoiceListItemFilterForm(NetBoxModelFilterSetForm):
    model = ChoiceListItem
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
        FieldSet('choice_list_id', 'is_active', name=_('Attributes')),
    )
    choice_list_id = DynamicModelMultipleChoiceField(
        label=_('Choice list'), queryset=ChoiceList.objects.all(), required=False
    )
    is_active = forms.NullBooleanField(
        label=_('Active'), required=False, widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    tag = TagFilterField(model)


class ApplicationInstallationFilterForm(NetBoxModelFilterSetForm):
    model = ApplicationInstallation
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
        FieldSet('application_id', 'virtual_machine_id', name=_('Attributes')),
    )
    application_id = DynamicModelMultipleChoiceField(label=_('Application'), queryset=Application.objects.all(),
                                                     required=False)
    virtual_machine_id = DynamicModelMultipleChoiceField(label=_('Virtual machine'), required=False,
                                                         queryset=VirtualMachine.objects.all())
    tag = TagFilterField(model)


class SupplierFilterForm(NetBoxModelFilterSetForm):
    model = Supplier
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
    )
    tag = TagFilterField(model)


class ApplicationFilterForm(NetBoxModelFilterSetForm):
    model = Application
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
        FieldSet('tenant_id', 'is_active', 'support_end__lte', name=_('Attributes')),
    )
    tenant_id = DynamicModelMultipleChoiceField(label=_('Tenant'), queryset=Tenant.objects.all(), required=False,
                                                null_option='None', context=TENANT_CONTEXT)
    is_active = forms.NullBooleanField(
        label=_('Active'), required=False, widget=forms.Select(choices=BOOLEAN_WITH_BLANK_CHOICES)
    )
    support_end__lte = forms.DateField(label=_('Support ends by'), required=False, widget=DatePicker())
    tag = TagFilterField(model)


class TemplateQuestionFilterForm(NetBoxModelFilterSetForm):
    model = TemplateQuestion
    fieldsets = (
        FieldSet('q', 'filter_id', 'tag'),
        FieldSet('template_id', 'filled_by', 'type', 'target', 'choice_list_id', 'required', name=_('Attributes')),
    )
    template_id = DynamicModelMultipleChoiceField(
        label=_('Template'), queryset=ChangeTemplate.objects.all(), required=False
    )
    type = forms.MultipleChoiceField(label=_('Type'), choices=QuestionTypeChoices, required=False)
    filled_by = forms.MultipleChoiceField(label=_('Filled in by'), choices=QuestionFilledByChoices, required=False)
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


class EvidenceValidatorForm(NetBoxModelForm):
    fieldsets = (FieldSet('name', 'description', 'pattern', 'message', 'examples', 'tags',
                          name=_('Evidence validator')),)

    class Meta:
        model = EvidenceValidator
        fields = ('name', 'description', 'pattern', 'message', 'examples', 'tags')
        widgets = {'pattern': forms.Textarea(attrs={'rows': 3, 'class': 'font-monospace'}),
                   'examples': forms.Textarea(attrs={'rows': 4})}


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


class SupplierForm(NetBoxModelForm):
    fieldsets = (FieldSet('name', 'description', 'tags', name=_('Supplier')),)

    class Meta:
        model = Supplier
        fields = ('name', 'description', 'comments', 'tags')

    comments = CommentField()


class ApplicationForm(NetBoxModelForm):
    """The supplier comes from the table in use (see applications.supplier_model)."""
    supplier = DynamicModelChoiceField(label=_('Supplier'), queryset=Supplier.objects.none(), required=False)
    tenant = DynamicModelChoiceField(
        label=_('Tenant'), queryset=Tenant.objects.all(), required=False, context=TENANT_CONTEXT,
        help_text=_('Only for an application dedicated to one tenant: it is offered only for its requests'))
    comments = CommentField()

    fieldsets = (
        FieldSet('name', 'description', 'supplier', 'tenant', 'is_active', 'tags', name=_('Application')),
        FieldSet('support_channel', 'support_end', 'update_channel', 'internal_contact', name=_('Support')),
    )

    class Meta:
        model = Application
        fields = ('name', 'description', 'tenant', 'is_active', 'support_channel', 'support_end', 'update_channel',
                  'internal_contact', 'comments', 'tags')
        widgets = {'support_end': DatePicker()}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        model = applications.supplier_model()
        self.fields['supplier'] = DynamicModelChoiceField(
            label=_('Supplier'), queryset=model.objects.all(), required=False, quick_add=True)
        if isinstance(self.instance.supplier, model):
            self.initial.setdefault('supplier', self.instance.supplier_id)

    def _post_clean(self):
        if 'supplier' in self.cleaned_data:
            self.instance.supplier = self.cleaned_data['supplier']
        super()._post_clean()


class ApplicationInstallationForm(NetBoxModelForm):
    application = DynamicModelChoiceField(label=_('Application'), queryset=Application.objects.all())
    virtual_machine = DynamicModelChoiceField(label=_('Virtual machine'), queryset=VirtualMachine.objects.all(),
                                              selector=True)

    fieldsets = (FieldSet('application', 'virtual_machine', 'tags', name=_('Application installation')),)

    class Meta:
        model = ApplicationInstallation
        fields = ('application', 'virtual_machine', 'tags')


class TemplateQuestionForm(NetBoxModelForm):
    template = DynamicModelChoiceField(label=_('Template'), queryset=ChangeTemplate.objects.all())
    choice_list = DynamicModelChoiceField(label=_('Choice list'), queryset=ChoiceList.objects.all(), required=False)

    fieldsets = (
        FieldSet('template', 'section', 'code', 'label', 'help_text', 'filled_by', 'position', name=_('Question')),
        FieldSet('type', 'choice_list', 'choices', 'object_filter', 'table', 'required', 'default', 'condition',
                 'target', 'tags', name=_('Answer')),
    )

    class Meta:
        model = TemplateQuestion
        fields = ('template', 'section', 'code', 'label', 'help_text', 'filled_by', 'position', 'type', 'choice_list',
                  'choices', 'object_filter', 'table', 'required', 'default', 'condition', 'target', 'tags')


#
# Bulk import (CSV / JSON / YAML) and bulk edit
#

class PositionImportMixin(forms.Form):
    """The position column is optional in an import: rows without it get the model default."""
    position = forms.IntegerField(label=_('Position'), required=False, min_value=0)

    def clean_position(self):
        position = self.cleaned_data.get('position')
        return self._meta.model._meta.get_field('position').get_default() if position is None else position


class ChangeTemplateImportForm(NetBoxModelImportForm):
    change_type = CSVChoiceField(label=_('Type'), choices=ChangeTypeChoices, required=False)

    class Meta:
        model = ChangeTemplate
        fields = ('name', 'change_type', 'description', 'title_template', 'is_active', 'default_impact_analysis',
                  'default_implementation_plan', 'default_rollback_plan', 'comments', 'tags')


class ChangeTemplateBulkEditForm(NetBoxModelBulkEditForm):
    model = ChangeTemplate
    change_type = forms.ChoiceField(label=_('Type'), choices=add_blank_choice(ChangeTypeChoices), required=False)
    description = forms.CharField(label=_('Description'), max_length=200, required=False)
    is_active = forms.NullBooleanField(label=_('Active'), required=False, widget=BulkEditNullBooleanSelect)
    fieldsets = (FieldSet('change_type', 'description', 'is_active'),)
    nullable_fields = ('description', 'title_template')


class ChecklistTemplateItemImportForm(PositionImportMixin, NetBoxModelImportForm):
    template = CSVModelChoiceField(label=_('Template'), queryset=ChangeTemplate.objects.all(), to_field_name='name')
    performer = CSVChoiceField(label=_('Performer'), choices=PerformerChoices, required=False)
    requirement = CSVChoiceField(label=_('Requirement'), choices=RequirementChoices, required=False)
    binding = CSVChoiceField(label=_('Effect on the next items'), choices=BindingChoices, required=False)

    class Meta:
        model = ChecklistTemplateItem
        fields = ('template', 'position', 'phase', 'code', 'title', 'instructions', 'performer', 'evidence_required',
                  'evidence_hint', 'evidence_validator', 'na_when', 'requirement', 'binding', 'depends_on', 'tags')


class ChecklistTemplateItemBulkEditForm(NetBoxModelBulkEditForm):
    model = ChecklistTemplateItem
    phase = forms.CharField(label=_('Phase'), max_length=100, required=False)
    performer = forms.ChoiceField(label=_('Performer'), choices=add_blank_choice(PerformerChoices), required=False)
    evidence_required = forms.NullBooleanField(
        label=_('Evidence required'), required=False, widget=BulkEditNullBooleanSelect
    )
    requirement = forms.ChoiceField(label=_('Requirement'), choices=add_blank_choice(RequirementChoices), required=False)
    binding = forms.ChoiceField(label=_('Effect on the next items'), choices=add_blank_choice(BindingChoices),
                                required=False)
    fieldsets = (FieldSet('phase', 'performer', 'evidence_required', 'requirement', 'binding'),)
    nullable_fields = ('evidence_hint', 'evidence_validator', 'na_when', 'depends_on')


class ChangeObjectBulkEditForm(NetBoxModelBulkEditForm):
    model = ChangeObject
    role = forms.ChoiceField(label=_('Role'), choices=add_blank_choice(ChangeObjectRoleChoices), required=False)
    fieldsets = (FieldSet('role'),)


class EvidenceValidatorImportForm(NetBoxModelImportForm):

    class Meta:
        model = EvidenceValidator
        fields = ('name', 'description', 'pattern', 'message', 'examples', 'tags')


class EvidenceValidatorBulkEditForm(NetBoxModelBulkEditForm):
    model = EvidenceValidator
    description = forms.CharField(label=_('Description'), max_length=200, required=False)
    message = forms.CharField(label=_('Message'), max_length=200, required=False)
    fieldsets = (FieldSet('description', 'message'),)
    nullable_fields = ('description', 'message')


class ChoiceListImportForm(NetBoxModelImportForm):

    class Meta:
        model = ChoiceList
        fields = ('name', 'description', 'tags')


class ChoiceListBulkEditForm(NetBoxModelBulkEditForm):
    model = ChoiceList
    description = forms.CharField(label=_('Description'), max_length=200, required=False)
    fieldsets = (FieldSet('description'),)
    nullable_fields = ('description',)


class ChoiceListItemImportForm(PositionImportMixin, NetBoxModelImportForm):
    choice_list = CSVModelChoiceField(label=_('Choice list'), queryset=ChoiceList.objects.all(), to_field_name='name')

    class Meta:
        model = ChoiceListItem
        fields = ('choice_list', 'value', 'comment', 'is_active', 'position', 'tags')


class ChoiceListItemBulkEditForm(NetBoxModelBulkEditForm):
    model = ChoiceListItem
    comment = forms.CharField(label=_('Comment'), max_length=200, required=False)
    is_active = forms.NullBooleanField(label=_('Active'), required=False, widget=BulkEditNullBooleanSelect)
    fieldsets = (FieldSet('comment', 'is_active'),)
    nullable_fields = ('comment',)


class SupplierImportForm(NetBoxModelImportForm):

    class Meta:
        model = Supplier
        fields = ('name', 'description', 'comments', 'tags')


class SupplierBulkEditForm(NetBoxModelBulkEditForm):
    model = Supplier
    description = forms.CharField(label=_('Description'), max_length=200, required=False)
    fieldsets = (FieldSet('description'),)
    nullable_fields = ('description',)


class ApplicationImportForm(NetBoxModelImportForm):
    supplier = CSVModelChoiceField(label=_('Supplier'), queryset=Supplier.objects.none(), to_field_name='name',
                                   required=False)
    tenant = CSVModelChoiceField(label=_('Tenant'), queryset=Tenant.objects.all(), to_field_name='name',
                                 required=False)

    class Meta:
        model = Application
        fields = ('name', 'description', 'tenant', 'is_active', 'support_channel', 'support_end', 'update_channel',
                  'internal_contact', 'comments', 'tags')

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['supplier'].queryset = applications.supplier_model().objects.all()

    def _post_clean(self):
        if 'supplier' in self.cleaned_data and (self.cleaned_data['supplier'] or not self.instance.pk):
            self.instance.supplier = self.cleaned_data['supplier']
        super()._post_clean()


class ApplicationInstallationImportForm(NetBoxModelImportForm):
    application = CSVModelChoiceField(label=_('Application'), queryset=Application.objects.all(),
                                      to_field_name='name')
    virtual_machine = CSVModelChoiceField(label=_('Virtual machine'), queryset=VirtualMachine.objects.all(),
                                          to_field_name='name')

    class Meta:
        model = ApplicationInstallation
        fields = ('application', 'virtual_machine', 'tags')


class ApplicationBulkEditForm(NetBoxModelBulkEditForm):
    model = Application
    description = forms.CharField(label=_('Description'), max_length=200, required=False)
    tenant = DynamicModelChoiceField(label=_('Tenant'), queryset=Tenant.objects.all(), required=False,
                                     context=TENANT_CONTEXT)
    support_channel = forms.CharField(label=_('Support channel'), max_length=200, required=False)
    support_end = forms.DateField(label=_('Support end date'), required=False, widget=DatePicker())
    update_channel = forms.CharField(label=_('Update channel'), max_length=200, required=False)
    internal_contact = forms.CharField(label=_('Internal contact'), max_length=200, required=False)
    is_active = forms.NullBooleanField(label=_('Active'), required=False, widget=BulkEditNullBooleanSelect)
    fieldsets = (FieldSet('description', 'tenant', 'is_active', 'support_channel', 'support_end', 'update_channel',
                          'internal_contact'),)
    nullable_fields = ('description', 'tenant', 'support_channel', 'support_end', 'update_channel',
                       'internal_contact')


class TemplateQuestionImportForm(PositionImportMixin, NetBoxModelImportForm):
    template = CSVModelChoiceField(label=_('Template'), queryset=ChangeTemplate.objects.all(), to_field_name='name')
    type = CSVChoiceField(label=_('Type'), choices=QuestionTypeChoices)
    choice_list = CSVModelChoiceField(
        label=_('Choice list'), queryset=ChoiceList.objects.all(), to_field_name='name', required=False
    )
    target = CSVChoiceField(label=_('Change field'), choices=QuestionTargetChoices, required=False)
    filled_by = CSVChoiceField(label=_('Filled in by'), choices=QuestionFilledByChoices, required=False,
                               help_text=_('Default: requester'))

    class Meta:
        model = TemplateQuestion
        fields = ('template', 'position', 'section', 'code', 'label', 'help_text', 'filled_by', 'type', 'choice_list',
                  'choices', 'object_filter', 'table', 'required', 'default', 'condition', 'target', 'tags')

    def clean_filled_by(self):
        return self.cleaned_data.get('filled_by') or QuestionFilledByChoices.REQUESTER


class TemplateQuestionBulkEditForm(NetBoxModelBulkEditForm):
    model = TemplateQuestion
    section = forms.CharField(label=_('Section'), max_length=100, required=False)
    required = forms.NullBooleanField(label=_('Required'), required=False, widget=BulkEditNullBooleanSelect)
    filled_by = forms.ChoiceField(label=_('Filled in by'), choices=add_blank_choice(QuestionFilledByChoices),
                                  required=False)
    fieldsets = (FieldSet('section', 'filled_by', 'required'),)
    nullable_fields = ('help_text', 'default', 'condition')


class ChangeTemplateFileImportForm(forms.Form):
    """Full template specification (questions, choice lists, checklist) as in import_change_template."""
    file = forms.FileField(label=_('Template file (JSON)'), required=False)
    data = forms.CharField(
        label=_('Or paste the JSON'), required=False, widget=forms.Textarea(attrs={'rows': 12, 'class': 'font-monospace'})
    )
    prune = forms.BooleanField(
        label=_('Delete questions and items missing from the file'), required=False
    )
    dry_run = forms.BooleanField(label=_('Dry run (check only, save nothing)'), required=False, initial=True)

    def clean(self):
        data = super().clean()
        upload = data.get('file')
        if upload:
            try:
                data['text'] = upload.read().decode('utf-8')
            except UnicodeDecodeError:
                raise forms.ValidationError(_('The file is not UTF-8 text.'))
        elif data.get('data', '').strip():
            data['text'] = data['data']
        else:
            raise forms.ValidationError(_('Upload a file or paste its content.'))
        return data
