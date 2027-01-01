# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

import re

from django.conf import settings
from django.contrib.contenttypes.fields import GenericForeignKey
from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models.functions import Lower
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from netbox.models import NetBoxModel

from .choices import (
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
    PriorityChoices,
    QuestionFilledByChoices,
    QuestionTargetChoices,
    QuestionTypeChoices,
    RequirementChoices,
)

__all__ = (
    'Application',
    'ApplicationInstallation',
    'Approval',
    'Change',
    'ChangeObject',
    'ChangeTemplate',
    'ChoiceList',
    'ChoiceListItem',
    'TemplateQuestion',
    'ChecklistItem',
    'ChecklistTemplateItem',
    'Supplier',
)


class ChangeTemplate(NetBoxModel):
    """A kind of change (e.g. "New VM") with its predefined checklist."""
    name = models.CharField(verbose_name=_('name'), max_length=100, unique=True)
    change_type = models.CharField(
        verbose_name=_('change type'),
        max_length=20,
        choices=ChangeTypeChoices,
        default=ChangeTypeChoices.NORMAL,
    )
    description = models.CharField(verbose_name=_('description'), max_length=200, blank=True)
    is_active = models.BooleanField(verbose_name=_('active'), default=True)
    title_template = models.CharField(
        verbose_name=_('title template'),
        max_length=200,
        blank=True,
        help_text=_('Title generated from the answers when left empty, e.g. "New VM – {A2} – {B3|short} ({C1|short})"; '
                    '"|short" keeps the text before " – "'),
    )
    default_impact_analysis = models.TextField(verbose_name=_('default impact analysis'), blank=True)
    default_implementation_plan = models.TextField(verbose_name=_('default implementation plan'), blank=True)
    default_rollback_plan = models.TextField(verbose_name=_('default rollback plan'), blank=True)
    comments = models.TextField(verbose_name=_('comments'), blank=True)

    clone_fields = ('change_type', 'is_active')

    # Change field <- template default, copied when a change is created with the field empty.
    DEFAULT_TEXTS = {
        'impact_analysis': 'default_impact_analysis',
        'implementation_plan': 'default_implementation_plan',
        'rollback_plan': 'default_rollback_plan',
    }

    class Meta:
        ordering = ('name',)
        verbose_name = _('change template')
        verbose_name_plural = _('change templates')

    def __str__(self):
        return self.name

    def get_change_type_color(self):
        return ChangeTypeChoices.colors.get(self.change_type)


class ChecklistItemFields(models.Model):
    """Fields shared by a template item and its per-change copy."""
    phase = models.CharField(verbose_name=_('phase'), max_length=100)
    code = models.CharField(verbose_name=_('code'), max_length=20)
    title = models.CharField(verbose_name=_('title'), max_length=200)
    instructions = models.TextField(
        verbose_name=_('instructions'),
        blank=True,
        help_text=_('How to do it, or a reference (Markdown)'),
    )
    evidence_required = models.BooleanField(verbose_name=_('evidence required'), default=False)
    evidence_hint = models.CharField(
        verbose_name=_('expected evidence'),
        max_length=200,
        blank=True,
        help_text=_('What the evidence should show (shown as a hint)'),
    )
    evidence_validator = models.CharField(
        verbose_name=_('evidence validator'),
        max_length=50,
        blank=True,
        help_text=_('Name of a validator from the plugin configuration (e.g. "hostname")'),
    )
    na_when = models.CharField(
        verbose_name=_('not applicable when'),
        max_length=100,
        blank=True,
        help_text=_('Condition on the request answers that makes the item not applicable (e.g. "E1 = No")'),
    )
    requirement = models.CharField(
        verbose_name=_('requirement'),
        max_length=20,
        choices=RequirementChoices,
        default=RequirementChoices.MANDATORY,
        help_text=_('Mandatory items must be completed before the verification; optional ones can be left undone; '
                    'disabled ones are not copied to new changes'),
    )
    binding = models.CharField(
        verbose_name=_('effect on the next items'),
        max_length=20,
        choices=BindingChoices,
        default=BindingChoices.NONE,
        help_text=_('Hard: the next items wait until it is done. Soft: until it is done or marked as not '
                    'applicable, with a reason. Deferrable: it can be postponed, with a reason, and nothing waits '
                    'for it'),
    )
    depends_on = models.CharField(
        verbose_name=_('depends on'),
        max_length=200,
        blank=True,
        help_text=_('Codes of items to complete, or of questions to answer, before this item (e.g. "3.1, R1")'),
    )
    performer = models.CharField(
        verbose_name=_('performed by'),
        max_length=20,
        choices=PerformerChoices,
        default=PerformerChoices.EXECUTOR,
    )
    position = models.PositiveSmallIntegerField(verbose_name=_('position'), default=100)

    COPY_FIELDS = (
        'phase', 'code', 'title', 'instructions', 'evidence_required', 'evidence_hint', 'evidence_validator',
        'na_when', 'requirement', 'binding', 'depends_on', 'performer', 'position',
    )

    class Meta:
        abstract = True

    def get_requirement_color(self):
        return RequirementChoices.colors.get(self.requirement)

    def get_binding_color(self):
        return BindingChoices.colors.get(self.binding)

    @property
    def dependencies(self):
        """Codes named by "depends on"."""
        return [code.strip() for code in self.depends_on.split(',') if code.strip()]


class ChecklistTemplateItem(ChecklistItemFields, NetBoxModel):
    template = models.ForeignKey(
        to=ChangeTemplate,
        on_delete=models.CASCADE,
        related_name='items',
        verbose_name=_('template'),
    )

    class Meta:
        ordering = ('template', 'position', 'pk')
        constraints = (
            models.UniqueConstraint(fields=('template', 'code'), name='%(app_label)s_%(class)s_unique_code'),
        )
        verbose_name = _('checklist template item')
        verbose_name_plural = _('checklist template items')

    def clean(self):
        super().clean()
        if self.evidence_validator:
            from .validators import get
            if get(self.evidence_validator) is None:
                raise ValidationError({'evidence_validator': _(
                    'Unknown evidence validator "{name}": define it under Changes → Evidence validators.').format(
                    name=self.evidence_validator)})
        if self.requirement == RequirementChoices.OPTIONAL and self.binding in BindingChoices.LOCKING:
            raise ValidationError({'binding': _('The next items cannot wait for an optional item.')})
        if self.depends_on and self.template_id:
            earlier = set(ChecklistTemplateItem.objects.filter(
                template=self.template_id, position__lte=self.position).exclude(pk=self.pk)
                .values_list('code', flat=True))
            earlier |= set(self.template.questions.values_list('code', flat=True))
            if unknown := [code for code in self.dependencies if code == self.code or code not in earlier]:
                raise ValidationError({'depends_on': _('Not an earlier item or a question: {codes}').format(
                    codes=', '.join(unknown))})

    def __str__(self):
        return f'{self.code} {self.title}'


class Change(NetBoxModel):
    template = models.ForeignKey(
        to=ChangeTemplate,
        on_delete=models.PROTECT,
        related_name='changes',
        verbose_name=_('template'),
    )
    change_type = models.CharField(
        verbose_name=_('change type'),
        max_length=20,
        choices=ChangeTypeChoices,
        default=ChangeTypeChoices.NORMAL,
    )
    title = models.CharField(verbose_name=_('title'), max_length=200)
    status = models.CharField(
        verbose_name=_('status'),
        max_length=20,
        choices=ChangeStatusChoices,
        default=ChangeStatusChoices.DRAFT,
        editable=False,  # changed only by the workflow
    )
    requester = models.ForeignKey(
        to=settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='+',
        verbose_name=_('requester'),
    )
    assignee = models.ForeignKey(
        to=settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        related_name='+',
        blank=True,
        null=True,
        verbose_name=_('assignee'),
    )
    tenant = models.ForeignKey(
        to='tenancy.Tenant',
        on_delete=models.SET_NULL,
        related_name='+',
        blank=True,
        null=True,
        verbose_name=_('tenant'),
    )
    ticket = models.CharField(verbose_name=_('ticket'), max_length=50, blank=True)
    urgency = models.CharField(
        verbose_name=_('urgency'),
        max_length=20,
        choices=LevelChoices,
        default=LevelChoices.MEDIUM,
    )
    impact = models.CharField(
        verbose_name=_('impact'),
        max_length=20,
        choices=ImpactChoices,
        default=LevelChoices.MEDIUM,
    )
    planned_start = models.DateTimeField(verbose_name=_('planned start'), blank=True, null=True)
    planned_end = models.DateTimeField(verbose_name=_('planned end'), blank=True, null=True)
    description = models.TextField(verbose_name=_('description'), blank=True)
    impact_analysis = models.TextField(verbose_name=_('impact analysis'), blank=True)
    implementation_plan = models.TextField(verbose_name=_('implementation plan'), blank=True)
    rollback_plan = models.TextField(verbose_name=_('rollback plan'), blank=True)
    closure_summary = models.TextField(verbose_name=_('closure summary'), blank=True, editable=False)
    outcome = models.CharField(
        verbose_name=_('outcome'),
        max_length=20,
        choices=ChangeOutcomeChoices,
        blank=True,
        editable=False,
    )
    # status before the change became final (rejected, closed, cancelled): where "reopen" takes it back
    reopen_status = models.CharField(verbose_name=_('status before closing'), max_length=20,
                                     choices=ChangeStatusChoices, blank=True, editable=False)
    answers = models.JSONField(verbose_name=_('answers'), default=dict, blank=True)
    # netbox-branching is optional: the branch is referenced by primary key, its name kept for the record
    branch_pk = models.PositiveBigIntegerField(verbose_name=_('branch'), blank=True, null=True, unique=True,
                                               editable=False)
    branch_name = models.CharField(verbose_name=_('branch name'), max_length=100, blank=True, editable=False)
    # branches already merged when a further one was attached, oldest first: [{"id": ..., "name": ...}]
    merged_branches = models.JSONField(verbose_name=_('merged branches'), default=list, blank=True, editable=False)
    comments = models.TextField(verbose_name=_('comments'), blank=True)

    TEXT_FIELDS = ('title', 'description', 'impact_analysis', 'implementation_plan', 'rollback_plan', 'comments')
    # Answers can be changed until approval; the executor's answers (execution data) while executing.
    ANSWERS_EDITABLE = (ChangeStatusChoices.DRAFT, ChangeStatusChoices.REQUESTED)
    EXECUTION_DATA_EDITABLE = (ChangeStatusChoices.EXECUTING,)

    class Meta:
        ordering = ('-pk',)
        verbose_name = _('change')
        verbose_name_plural = _('changes')
        permissions = (
            ('approve', 'Approve or reject changes'),
            ('execute', 'Execute changes and their checklist'),
            ('verify', 'Verify and close changes'),
        )

    def __str__(self):
        return f'{self.number} {self.title}' if self.pk else self.title

    @property
    def number(self):
        return f'CHG-{self.pk:06d}' if self.pk else ''

    @property
    def branch(self):
        from .branching import get_branch
        return get_branch(self.branch_pk)

    @property
    def is_final(self):
        return self.status in ChangeStatusChoices.FINAL

    def get_status_color(self):
        return ChangeStatusChoices.colors.get(self.status)

    def get_change_type_color(self):
        return ChangeTypeChoices.colors.get(self.change_type)

    def get_outcome_color(self):
        return ChangeOutcomeChoices.colors.get(self.outcome)

    def get_urgency_color(self):
        return LevelChoices.colors.get(self.urgency)

    def get_impact_color(self):
        return ImpactChoices.colors.get(self.impact)

    @property
    def priority(self):
        return LevelChoices.RANK[self.urgency] + LevelChoices.RANK[self.impact] - 1

    def get_priority_display(self):
        return {c[0]: c[1] for c in PriorityChoices.CHOICES}[self.priority]

    def get_priority_color(self):
        return PriorityChoices.colors.get(self.priority)

    def clean(self):
        super().clean()
        if self.pk:
            stored = Change.objects.filter(pk=self.pk).values_list('status', flat=True).first()
            if stored in ChangeStatusChoices.FINAL:
                raise ValidationError(_('A change in a final state cannot be modified.'))
        if self.planned_start and self.planned_end and self.planned_end < self.planned_start:
            raise ValidationError({'planned_end': _('The planned end precedes the planned start.')})
        from .secret_filter import check_fields
        check_fields(self, self.TEXT_FIELDS)

    def save(self, *args, **kwargs):
        adding = self._state.adding
        previous_assignee = None
        if not self.title.strip() and self.template.title_template:
            from .answers import render_title
            self.title = render_title(self.template, self.answers)
        if adding:
            for field, default in ChangeTemplate.DEFAULT_TEXTS.items():
                if not getattr(self, field).strip():
                    setattr(self, field, getattr(self.template, default))
        else:
            previous_assignee = Change.objects.filter(pk=self.pk).values_list('assignee_id', flat=True).first()
        with transaction.atomic():
            super().save(*args, **kwargs)
            if adding:
                self.populate_checklist()
            if self.status in self.ANSWERS_EDITABLE + self.EXECUTION_DATA_EDITABLE:
                from .answers import apply_auto_na
                apply_auto_na(self)
        if self.assignee_id and self.assignee_id != previous_assignee:
            from .notifications import notify_assigned
            notify_assigned(self)

    def populate_checklist(self):
        """Copy the template checklist: later template edits must not alter this change."""
        ChecklistItem.objects.bulk_create([
            ChecklistItem(change=self, **{f: getattr(t, f) for f in ChecklistItemFields.COPY_FIELDS})
            for t in self.template.items.exclude(requirement=RequirementChoices.DISABLED)
        ])


class ChecklistItem(ChecklistItemFields, NetBoxModel):
    change = models.ForeignKey(
        to=Change,
        on_delete=models.CASCADE,
        related_name='checklist',
        verbose_name=_('change'),
    )
    status = models.CharField(
        verbose_name=_('status'),
        max_length=20,
        choices=ChecklistItemStatusChoices,
        default=ChecklistItemStatusChoices.TODO,
    )
    done_by = models.ForeignKey(
        to=settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='+',
        blank=True,
        null=True,
        verbose_name=_('done by'),
    )
    done_at = models.DateTimeField(verbose_name=_('done at'), blank=True, null=True)
    evidence = models.TextField(verbose_name=_('evidence'), blank=True)
    na_reason = models.CharField(verbose_name=_('reason for N/A or deferral'), max_length=200, blank=True)
    deferred_until = models.DateField(verbose_name=_('deferred until'), blank=True, null=True)
    auto_na = models.BooleanField(
        verbose_name=_('automatic N/A'),
        default=False,
        editable=False,
        help_text=_('Set not applicable by its condition on the answers'),
    )

    class Meta:
        ordering = ('change', 'position', 'pk')
        verbose_name = _('checklist item')
        verbose_name_plural = _('checklist items')

    def __str__(self):
        return f'{self.code} {self.title}'

    def get_absolute_url(self):
        return reverse('plugins:netbox_change_workflow:change', args=[self.change_id])

    def get_status_color(self):
        return ChecklistItemStatusChoices.colors.get(self.status)

    @property
    def is_complete(self):
        return self.status in ChecklistItemStatusChoices.COMPLETE

    @property
    def is_open(self):
        """Still to be completed before the change can go on to verification or closure."""
        return not self.is_complete and self.requirement == RequirementChoices.MANDATORY


class Approval(NetBoxModel):
    change = models.ForeignKey(
        to=Change,
        on_delete=models.CASCADE,
        related_name='approvals',
        verbose_name=_('change'),
    )
    approver = models.ForeignKey(
        to=settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='+',
        verbose_name=_('approver'),
    )
    decision = models.CharField(verbose_name=_('decision'), max_length=20, choices=ApprovalDecisionChoices)
    comment = models.TextField(verbose_name=_('comment'), blank=True)

    class Meta:
        ordering = ('change', 'pk')
        verbose_name = _('approval')
        verbose_name_plural = _('approvals')

    def __str__(self):
        return f'{self.change.number} {self.get_decision_display()}'

    def get_absolute_url(self):
        return reverse('plugins:netbox_change_workflow:change', args=[self.change_id])

    def get_decision_color(self):
        return ApprovalDecisionChoices.colors.get(self.decision)


class ChangeObject(NetBoxModel):
    """A NetBox object created, modified, removed or otherwise involved in a change."""
    change = models.ForeignKey(
        to=Change,
        on_delete=models.CASCADE,
        related_name='linked_objects',
        verbose_name=_('change'),
    )
    object_type = models.ForeignKey(
        to='contenttypes.ContentType',
        on_delete=models.PROTECT,
        related_name='+',
        verbose_name=_('object type'),
    )
    object_id = models.PositiveBigIntegerField(verbose_name=_('object ID'))
    object = GenericForeignKey(ct_field='object_type', fk_field='object_id')
    # Kept so the record still says what was involved after the object is deleted.
    object_repr = models.CharField(verbose_name=_('object'), max_length=200, editable=False)
    role = models.CharField(
        verbose_name=_('role'),
        max_length=20,
        choices=ChangeObjectRoleChoices,
        default=ChangeObjectRoleChoices.INVOLVED,
    )

    class Meta:
        ordering = ('change', 'object_type', 'object_id')
        indexes = (models.Index(fields=('object_type', 'object_id')),)
        constraints = (
            models.UniqueConstraint(
                fields=('change', 'object_type', 'object_id'), name='%(app_label)s_%(class)s_unique_object'
            ),
        )
        verbose_name = _('change object')
        verbose_name_plural = _('change objects')

    def __str__(self):
        return f'{self.change.number} → {self.object_repr}'

    def get_absolute_url(self):
        return reverse('plugins:netbox_change_workflow:change', args=[self.change_id])

    def get_role_color(self):
        return ChangeObjectRoleChoices.colors.get(self.role)

    def clean(self):
        super().clean()
        if self.change_id and self.change.is_final:
            raise ValidationError(_('Objects cannot be linked to a change in a final state.'))
        if self.object_type_id and self.object is None:
            raise ValidationError(_('The object does not exist.'))

    def save(self, *args, **kwargs):
        if self.object is not None:
            self.object_repr = str(self.object)[:200]
        super().save(*args, **kwargs)


class EvidenceValidator(NetBoxModel):
    """
    A named pattern for the evidence of checklist items (host names, VLAN names…), managed as data:
    items refer to it by name. Validators in PLUGINS_CONFIG['evidence_validators'] still work;
    one defined here with the same name takes precedence.
    """
    name = models.CharField(verbose_name=_('name'), max_length=50, unique=True,
                            help_text=_('Referred to by the checklist items, e.g. "hostname"'))
    pattern = models.TextField(verbose_name=_('pattern'),
                               help_text=_('Python regular expression; the whole evidence must match it'))
    message = models.CharField(verbose_name=_('message'), max_length=200, blank=True,
                               help_text=_('Shown when the evidence does not match'))
    examples = models.TextField(verbose_name=_('valid examples'), blank=True,
                                help_text=_('One per line: each must match the pattern, checked on save'))
    description = models.CharField(verbose_name=_('description'), max_length=200, blank=True)

    class Meta:
        ordering = ('name',)
        verbose_name = _('evidence validator')
        verbose_name_plural = _('evidence validators')

    def __str__(self):
        return self.name

    def clean(self):
        super().clean()
        if self.name and not re.fullmatch(r'[A-Za-z][\w-]*', self.name):
            raise ValidationError({'name': _('Letters, digits, "_" and "-", starting with a letter.')})
        try:
            compiled = re.compile(self.pattern)
        except re.error as exc:
            raise ValidationError({'pattern': _('Not a valid regular expression: {error}').format(error=exc)})
        wrong = [e for e in self.example_list() if not compiled.fullmatch(e)]
        if wrong:
            raise ValidationError({'examples': _('Not matched by the pattern: {examples}').format(
                examples=', '.join(wrong))})

    def example_list(self):
        return [line.strip() for line in self.examples.splitlines() if line.strip()]


class ChoiceList(NetBoxModel):
    """A list of values offered by template questions (products, backup jobs, OS versions…), managed as data."""
    name = models.CharField(verbose_name=_('name'), max_length=100, unique=True)
    description = models.CharField(verbose_name=_('description'), max_length=200, blank=True)

    class Meta:
        ordering = ('name',)
        verbose_name = _('choice list')
        verbose_name_plural = _('choice lists')

    def __str__(self):
        return self.name

    def values(self, active_only=True):
        items = self.items.filter(is_active=True) if active_only else self.items.all()
        return list(items.values_list('value', flat=True))


class ChoiceListItem(NetBoxModel):
    choice_list = models.ForeignKey(
        to=ChoiceList,
        on_delete=models.CASCADE,
        related_name='items',
        verbose_name=_('choice list'),
    )
    value = models.CharField(verbose_name=_('value'), max_length=200)
    comment = models.CharField(verbose_name=_('comment'), max_length=200, blank=True,
                               help_text=_('Where the value comes from, or notes'))
    is_active = models.BooleanField(verbose_name=_('active'), default=True,
                                    help_text=_('Inactive values are no longer offered; existing answers keep them'))
    position = models.PositiveSmallIntegerField(verbose_name=_('position'), default=100)

    class Meta:
        ordering = ('choice_list', 'position', 'value')
        constraints = (
            models.UniqueConstraint(fields=('choice_list', 'value'), name='%(app_label)s_%(class)s_unique_value'),
        )
        verbose_name = _('choice list item')
        verbose_name_plural = _('choice list items')

    def __str__(self):
        return self.value

    def get_absolute_url(self):
        return self.choice_list.get_absolute_url()


class Supplier(NetBoxModel):
    """
    Supplier of applications. Used only when no other plugin holds the suppliers
    (see applications.supplier_model).
    """
    name = models.CharField(verbose_name=_('name'), max_length=100)
    description = models.CharField(verbose_name=_('description'), max_length=200, blank=True)
    comments = models.TextField(verbose_name=_('comments'), blank=True)

    class Meta:
        ordering = ('name',)
        constraints = (
            models.UniqueConstraint(Lower('name'), name='%(app_label)s_%(class)s_unique_name',
                                    violation_error_message=_('A supplier with this name already exists.')),
        )
        verbose_name = _('supplier')
        verbose_name_plural = _('suppliers')

    def __str__(self):
        return self.name


class Application(NetBoxModel):
    """An application installed on the systems, beyond what the support of the operating system covers."""
    name = models.CharField(verbose_name=_('name'), max_length=100)
    description = models.CharField(verbose_name=_('description'), max_length=200, blank=True)
    # The supplier table may belong to another plugin: no foreign key, see applications.py
    supplier_type = models.ForeignKey(to='contenttypes.ContentType', on_delete=models.SET_NULL, related_name='+',
                                      blank=True, null=True, editable=False, verbose_name=_('supplier type'))
    supplier_id = models.PositiveBigIntegerField(verbose_name=_('supplier ID'), blank=True, null=True,
                                                 editable=False)
    supplier = GenericForeignKey(ct_field='supplier_type', fk_field='supplier_id')
    supplier_name = models.CharField(verbose_name=_('supplier'), max_length=200, blank=True, editable=False)
    tenant = models.ForeignKey(
        to='tenancy.Tenant',
        on_delete=models.PROTECT,
        related_name='+',
        blank=True,
        null=True,
        verbose_name=_('tenant'),
        help_text=_('Only for an application dedicated to one tenant: it is offered only for its requests'),
    )
    support_channel = models.CharField(verbose_name=_('support channel'), max_length=200, blank=True,
                                       help_text=_('Portal, e-mail or phone where support is requested'))
    support_end = models.DateField(verbose_name=_('support end date'), blank=True, null=True)
    update_channel = models.CharField(verbose_name=_('update channel'), max_length=200, blank=True,
                                      help_text=_('Where updates and vulnerabilities are announced'))
    internal_contact = models.CharField(verbose_name=_('internal contact'), max_length=200, blank=True,
                                        help_text=_('Who follows the application in the organization'))
    is_active = models.BooleanField(verbose_name=_('active'), default=True,
                                    help_text=_('Inactive values are no longer offered; existing answers keep them'))
    comments = models.TextField(verbose_name=_('comments'), blank=True)

    clone_fields = ('tenant', 'support_channel', 'update_channel', 'internal_contact')
    TEXT_FIELDS = ('description', 'support_channel', 'update_channel', 'internal_contact', 'comments')

    class Meta:
        ordering = ('name', 'pk')
        constraints = (
            models.UniqueConstraint(Lower('name'), 'tenant', name='%(app_label)s_%(class)s_unique_name_tenant',
                                    violation_error_message=_('This tenant already has an application with this '
                                                              'name.')),
            models.UniqueConstraint(Lower('name'), condition=models.Q(tenant=None),
                                    name='%(app_label)s_%(class)s_unique_name',
                                    violation_error_message=_('An application with this name already exists.')),
        )
        indexes = (models.Index(fields=('supplier_type', 'supplier_id')),)
        verbose_name = _('application')
        verbose_name_plural = _('applications')

    def __str__(self):
        return self.name

    @property
    def support_expired(self):
        return self.support_end is not None and self.support_end < timezone.localdate()

    @property
    def label(self):
        """Text in the request form: name, supplier and whether the support has ended."""
        text = ' – '.join(filter(None, (self.name, self.supplier_name)))
        if self.support_expired:
            text += ' (' + _('support ended on {date}').format(date=self.support_end.isoformat()) + ')'
        return text

    def clean(self):
        super().clean()
        from .secret_filter import check_fields
        check_fields(self, self.TEXT_FIELDS)

    def save(self, *args, **kwargs):
        if self.supplier is not None:
            self.supplier_name = str(self.supplier)[:200]
        elif not self.supplier_id:
            self.supplier_name = ''
        super().save(*args, **kwargs)


class ApplicationInstallation(NetBoxModel):
    """A virtual machine an application is installed on."""
    application = models.ForeignKey(to=Application, on_delete=models.CASCADE, related_name='installations',
                                    verbose_name=_('application'))
    # No constraint and no cascade in the database: a VM deleted inside a branch is still there in main,
    # where these records live. They are removed when the VM is deleted in main (see applications.py).
    virtual_machine = models.ForeignKey(to='virtualization.VirtualMachine', on_delete=models.DO_NOTHING,
                                        db_constraint=False, related_name='+', verbose_name=_('virtual machine'))
    change = models.ForeignKey(to=Change, on_delete=models.SET_NULL, related_name='+', blank=True, null=True,
                               editable=False, verbose_name=_('change'),
                               help_text=_('The change that installed it'))

    class Meta:
        ordering = ('application', 'pk')
        constraints = (
            models.UniqueConstraint(fields=('application', 'virtual_machine'),
                                    name='%(app_label)s_%(class)s_unique',
                                    violation_error_message=_('The application is already installed on this VM.')),
        )
        verbose_name = _('application installation')
        verbose_name_plural = _('application installations')

    def __str__(self):
        return f'{self.application} → {self.virtual_machine}'

    def get_absolute_url(self):
        return self.application.get_absolute_url()

    def clean(self):
        super().clean()
        if self.application_id and self.virtual_machine_id:
            dedicated, tenant = self.application.tenant_id, self.virtual_machine.tenant_id
            if dedicated and tenant and dedicated != tenant:
                raise ValidationError({'virtual_machine': _(
                    '{application} is dedicated to {tenant}, the VM belongs to another tenant.').format(
                        application=self.application, tenant=self.application.tenant)})


CODE_RE = re.compile(r'[A-Za-z]\w*')
_FILTER_RE = re.compile(r'^\s*(?P<field>[a-z][a-z0-9_]*)\s*=\s*(?P<code>[A-Za-z]\w*)\s*$')


def parse_object_filter(text):
    """[(lookup, question code)] from "tenant_id=A2, site_id=B1"; None if not understood."""
    pairs = []
    for part in (text or '').split(','):
        m = _FILTER_RE.match(part)
        if m is None:
            return None
        pairs.append((m['field'], m['code']))
    return pairs


def target_error(target, type_, table):
    """Why a question of this type cannot fill the target (None when it can)."""
    T, Q = QuestionTargetChoices, QuestionTypeChoices
    if target in (T.VIRTUAL_DISKS, T.DISK_CHANGES) and type_ != Q.TABLE:
        return _('The disks of the VM come from a table question.')
    if target == T.VIRTUAL_MACHINE and type_ != Q.VIRTUAL_MACHINE:
        return _('The VM to modify comes from a virtual machine question.')
    if target in (T.VCPUS, T.MEMORY_GB) and type_ != Q.INTEGER:
        return _('vCPUs and memory come from a number question.')
    if target == T.DISK_CHANGES:
        from .choices import DiskActionChoices
        columns = {c.get('name'): c for c in (table or {}).get('columns', []) if isinstance(c, dict)}
        actions = (table or {}).get('actions')
        if 'action' not in columns or not isinstance(actions, dict) or not actions or \
                not set(actions.values()) <= set(DiskActionChoices.values()):
            return _('A disk changes table needs an "action" column and "actions" mapping its values to '
                     'add, extend, shrink or remove.')
        if 'disk' not in columns or 'gb' not in columns:
            return _('A disk changes table needs the columns "disk" and "gb".')
    return None


class TemplateQuestion(NetBoxModel):
    """A question of the request form of a change template."""
    template = models.ForeignKey(
        to=ChangeTemplate,
        on_delete=models.CASCADE,
        related_name='questions',
        verbose_name=_('template'),
    )
    section = models.CharField(verbose_name=_('section'), max_length=100)
    code = models.CharField(verbose_name=_('code'), max_length=20,
                            help_text=_('Short identifier used in conditions and in the title template (e.g. "B3")'))
    label = models.CharField(verbose_name=_('label'), max_length=200)
    help_text = models.CharField(verbose_name=_('help text'), max_length=500, blank=True)
    type = models.CharField(verbose_name=_('type'), max_length=20, choices=QuestionTypeChoices)
    choice_list = models.ForeignKey(
        to=ChoiceList,
        on_delete=models.PROTECT,
        related_name='questions',
        blank=True,
        null=True,
        verbose_name=_('choice list'),
    )
    choices = models.TextField(verbose_name=_('choices'), blank=True,
                               help_text=_('One value per line, when no choice list is used'))
    object_filter = models.CharField(
        verbose_name=_('object filter'), max_length=200, blank=True,
        help_text=_('For NetBox objects: only those matching the answer to another question, e.g. "tenant_id=A2" '
                    '(several separated by commas)'),
    )
    table = models.JSONField(
        verbose_name=_('table definition'), default=dict, blank=True,
        help_text=_('For "table" questions: {"columns": [{"name", "label", "type": text|integer|select, "list" or '
                    '"choices", "required", "suffix", "pattern", "pattern_message"}], "first_row", "row_label", '
                    '"min_rows", "max_rows"}'),
    )
    required = models.BooleanField(verbose_name=_('required'), default=False)
    default = models.CharField(verbose_name=_('default'), max_length=200, blank=True)
    condition = models.CharField(verbose_name=_('shown only if'), max_length=200, blank=True,
                                 help_text=_('E.g. "E1 = Yes", "D7 ≠ None", "B5 not empty"'))
    target = models.CharField(verbose_name=_('change field'), max_length=20, choices=QuestionTargetChoices,
                              blank=True, help_text=_('Copy the answer into this field of the change'))
    filled_by = models.CharField(
        verbose_name=_('filled in by'), max_length=20, choices=QuestionFilledByChoices,
        default=QuestionFilledByChoices.REQUESTER,
        help_text=_('The requester answers in the request; the executor records the choices made while executing'),
    )
    position = models.PositiveSmallIntegerField(verbose_name=_('position'), default=100)

    class Meta:
        ordering = ('template', 'position', 'pk')
        constraints = (
            models.UniqueConstraint(fields=('template', 'code'), name='%(app_label)s_%(class)s_unique_code'),
        )
        verbose_name = _('template question')
        verbose_name_plural = _('template questions')

    def __str__(self):
        return f'{self.code} {self.label}'

    def get_absolute_url(self):
        return reverse('plugins:netbox_change_workflow:changetemplate', args=[self.template_id])

    def clean(self):
        super().clean()
        from .conditions import is_evaluable
        if self.code and not CODE_RE.fullmatch(self.code):
            raise ValidationError({'code': _('Letters, digits and "_", starting with a letter (e.g. "B3").')})
        if self.object_filter:
            if self.type not in (*QuestionTypeChoices.OBJECT_TYPES, QuestionTypeChoices.APPLICATIONS):
                raise ValidationError({'object_filter': _('Only NetBox object questions can be filtered.')})
            if parse_object_filter(self.object_filter) is None:
                raise ValidationError({'object_filter': _('Use "field=CODE", e.g. "tenant_id=A2".')})
            if self.type == QuestionTypeChoices.APPLICATIONS and \
                    [f for f, _code in parse_object_filter(self.object_filter)] != ['tenant_id']:
                raise ValidationError({'object_filter': _('The applications can be filtered only by tenant: '
                                                          '"tenant_id=CODE".')})
        if error := target_error(self.target, self.type, self.table):
            raise ValidationError({'target': error})
        if self.type in QuestionTypeChoices.CHOICE_TYPES and not (self.choice_list_id or self.choices.strip()):
            raise ValidationError({'choices': _('A selection needs a choice list or inline choices.')})
        if self.type == QuestionTypeChoices.TABLE:
            from .answers import table_definition_errors
            if errors := table_definition_errors(self.table):
                raise ValidationError({'table': errors})
        if self.condition and not is_evaluable(self.condition):
            raise ValidationError({'condition': _('Condition not understood: use "CODE = value", "CODE ≠ value", '
                                                  '"CODE empty" or "CODE not empty".')})
        if self.filled_by == QuestionFilledByChoices.EXECUTOR and self.target:
            raise ValidationError({'target': _('An executor question cannot fill a field of the change.')})
        if self.filled_by == QuestionFilledByChoices.REQUESTER and self.condition and self.template_id:
            from .conditions import referenced_code
            if TemplateQuestion.objects.filter(template=self.template_id, code=referenced_code(self.condition),
                                               filled_by=QuestionFilledByChoices.EXECUTOR).exists():
                raise ValidationError({'condition': _('A requester question cannot depend on an executor question.')})

    def get_choices(self):
        if self.choice_list_id:
            return self.choice_list.values()
        return [line.strip() for line in self.choices.splitlines() if line.strip()]
