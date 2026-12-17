# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from collections import OrderedDict

from django.contrib import messages
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.generic import View

from extras.models import JournalEntry
from netbox.object_actions import AddObject, BulkDelete, BulkEdit, BulkExport, BulkImport, ObjectAction
from netbox.views import generic
from utilities.views import register_model_view

from . import answers, branching, filtersets, forms, tables, vm_disks, vm_resources, workflow
from .branching import MainSchemaMixin
from .choices import (
    ChangeOutcomeChoices,
    ChecklistItemStatusChoices,
    LevelChoices,
    PerformerChoices,
    QuestionFilledByChoices,
    QuestionTypeChoices,
)
from .choices import ChangeStatusChoices as ChangeStatus
from .conditions import evaluate, referenced_code
from .models import (
    Change,
    ChangeObject,
    ChangeTemplate,
    ChecklistItem,
    ChecklistTemplateItem,
    ChoiceList,
    ChoiceListItem,
    EvidenceValidator,
    TemplateQuestion,
)
from .roles import REQUESTER, in_role
from .template_import import TemplateImporter, TemplateImportError


class ImportTemplateFile(ObjectAction):
    """Import a whole template (questions, choice lists, checklist) from its JSON specification."""
    name = 'import_file'
    label = _('Import from file')
    permissions_required = {'add'}
    template_name = 'buttons/import.html'


CONFIG_ACTIONS = (AddObject, BulkImport, BulkExport, BulkEdit, BulkDelete)


def _error_text(exc):
    if isinstance(exc, ValidationError):
        return ' '.join(exc.messages)
    return str(exc)


#
# Change templates
#

@register_model_view(ChangeTemplate, 'list', path='', detail=False)
class ChangeTemplateListView(MainSchemaMixin, generic.ObjectListView):
    queryset = ChangeTemplate.objects.prefetch_related('tags')
    actions = (AddObject, ImportTemplateFile, BulkImport, BulkExport, BulkEdit, BulkDelete)
    table = tables.ChangeTemplateTable
    filterset = filtersets.ChangeTemplateFilterSet
    filterset_form = forms.ChangeTemplateFilterForm


@register_model_view(ChangeTemplate)
class ChangeTemplateView(MainSchemaMixin, generic.ObjectView):
    queryset = ChangeTemplate.objects.all()

    def get_extra_context(self, request, instance):
        items_table = tables.ChecklistTemplateItemTable(instance.items.all())
        items_table.configure(request)
        questions_table = tables.TemplateQuestionTable(
            instance.questions.select_related('choice_list'), exclude=('template',)
        )
        questions_table.configure(request)
        return {'items_table': items_table, 'questions_table': questions_table}


@register_model_view(ChangeTemplate, 'pdf', path='pdf')
class ChangeTemplatePDFView(MainSchemaMixin, generic.ObjectView):
    """Blank request form of the template as a fillable PDF, to fill in on screen or by hand."""
    queryset = ChangeTemplate.objects.all()

    def get(self, request, **kwargs):
        from django.http import HttpResponse
        from django.utils.text import slugify

        from . import request_pdf
        instance = self.get_object(**kwargs)
        response = HttpResponse(request_pdf.build(instance, request.user), content_type='application/pdf')
        response['Content-Disposition'] = f'inline; filename="{slugify(instance.name) or "change-request"}.pdf"'
        return response


@register_model_view(ChangeTemplate, 'add', detail=False)
@register_model_view(ChangeTemplate, 'edit')
class ChangeTemplateEditView(MainSchemaMixin, generic.ObjectEditView):
    queryset = ChangeTemplate.objects.all()
    form = forms.ChangeTemplateForm


@register_model_view(ChangeTemplate, 'delete')
class ChangeTemplateDeleteView(MainSchemaMixin, generic.ObjectDeleteView):
    queryset = ChangeTemplate.objects.all()


@register_model_view(ChangeTemplate, 'bulk_import', path='import', detail=False)
class ChangeTemplateBulkImportView(MainSchemaMixin, generic.BulkImportView):
    queryset = ChangeTemplate.objects.all()
    model_form = forms.ChangeTemplateImportForm


@register_model_view(ChangeTemplate, 'bulk_edit', path='edit', detail=False)
class ChangeTemplateBulkEditView(MainSchemaMixin, generic.BulkEditView):
    queryset = ChangeTemplate.objects.all()
    filterset = filtersets.ChangeTemplateFilterSet
    table = tables.ChangeTemplateTable
    form = forms.ChangeTemplateBulkEditForm


@register_model_view(ChangeTemplate, 'bulk_delete', path='delete', detail=False)
class ChangeTemplateBulkDeleteView(MainSchemaMixin, generic.BulkDeleteView):
    queryset = ChangeTemplate.objects.all()
    filterset = filtersets.ChangeTemplateFilterSet
    table = tables.ChangeTemplateTable


@register_model_view(ChangeTemplate, 'import_file', path='import-file', detail=False)
class ChangeTemplateFileImportView(MainSchemaMixin, View):
    """Import a template from its JSON specification, as the import_change_template command does."""
    template_name = 'netbox_change_workflow/changetemplate_import.html'
    MODELS = ('changetemplate', 'checklisttemplateitem', 'templatequestion', 'choicelist', 'choicelistitem')

    def check_permissions(self, request):
        perms = [f'netbox_change_workflow.{action}_{model}' for model in self.MODELS for action in ('add', 'change')]
        if not request.user.has_perms(perms):
            raise PermissionDenied(_('Importing a template requires permission to add and change templates, their '
                                     'items and questions, choice lists and their values.'))

    def render(self, request, form, report=None):
        return render(request, self.template_name, {
            'form': form, 'report': report, 'return_url': reverse('plugins:netbox_change_workflow:changetemplate_list'),
        })

    def get(self, request):
        self.check_permissions(request)
        return self.render(request, forms.ChangeTemplateFileImportForm())

    def post(self, request):
        self.check_permissions(request)
        form = forms.ChangeTemplateFileImportForm(request.POST, request.FILES)
        if not form.is_valid():
            return self.render(request, form)
        importer = TemplateImporter()
        try:
            spec = importer.load(form.cleaned_data['text'])
            if spec.get('validators') and not request.user.has_perms([
                    'netbox_change_workflow.add_evidencevalidator', 'netbox_change_workflow.change_evidencevalidator']):
                raise TemplateImportError(_('The file defines evidence validators: importing it requires permission '
                                            'to add and change them.'))
            template = importer.run(spec, prune=form.cleaned_data['prune'], dry_run=form.cleaned_data['dry_run'])
        except (TemplateImportError, ValidationError) as exc:
            messages.error(request, _error_text(exc))
            return self.render(request, form, importer.messages)
        if template is None:  # dry run: show the report and keep the form filled in
            return self.render(request, form, importer.messages)
        messages.success(request, _('Template "{name}" imported.').format(name=template.name))
        return redirect(template.get_absolute_url())


#
# Checklist template items
#

@register_model_view(ChecklistTemplateItem, 'list', path='', detail=False)
class ChecklistTemplateItemListView(MainSchemaMixin, generic.ObjectListView):
    queryset = ChecklistTemplateItem.objects.select_related('template')
    actions = CONFIG_ACTIONS
    table = tables.ChecklistTemplateItemTable
    filterset = filtersets.ChecklistTemplateItemFilterSet
    filterset_form = forms.ChecklistTemplateItemFilterForm


@register_model_view(ChecklistTemplateItem)
class ChecklistTemplateItemView(MainSchemaMixin, generic.ObjectView):
    queryset = ChecklistTemplateItem.objects.all()


@register_model_view(ChecklistTemplateItem, 'add', detail=False)
@register_model_view(ChecklistTemplateItem, 'edit')
class ChecklistTemplateItemEditView(MainSchemaMixin, generic.ObjectEditView):
    queryset = ChecklistTemplateItem.objects.all()
    form = forms.ChecklistTemplateItemForm


@register_model_view(ChecklistTemplateItem, 'delete')
class ChecklistTemplateItemDeleteView(MainSchemaMixin, generic.ObjectDeleteView):
    queryset = ChecklistTemplateItem.objects.all()


@register_model_view(ChecklistTemplateItem, 'bulk_import', path='import', detail=False)
class ChecklistTemplateItemBulkImportView(MainSchemaMixin, generic.BulkImportView):
    queryset = ChecklistTemplateItem.objects.all()
    model_form = forms.ChecklistTemplateItemImportForm


@register_model_view(ChecklistTemplateItem, 'bulk_edit', path='edit', detail=False)
class ChecklistTemplateItemBulkEditView(MainSchemaMixin, generic.BulkEditView):
    queryset = ChecklistTemplateItem.objects.all()
    filterset = filtersets.ChecklistTemplateItemFilterSet
    table = tables.ChecklistTemplateItemTable
    form = forms.ChecklistTemplateItemBulkEditForm


@register_model_view(ChecklistTemplateItem, 'bulk_delete', path='delete', detail=False)
class ChecklistTemplateItemBulkDeleteView(MainSchemaMixin, generic.BulkDeleteView):
    queryset = ChecklistTemplateItem.objects.all()
    filterset = filtersets.ChecklistTemplateItemFilterSet
    table = tables.ChecklistTemplateItemTable


#
# Changes
#

@register_model_view(Change, 'list', path='', detail=False)
class ChangeListView(MainSchemaMixin, generic.ObjectListView):
    queryset = Change.objects.select_related('template', 'tenant', 'requester', 'assignee').prefetch_related('tags')
    actions = (AddObject, BulkExport)  # changes move only through the workflow
    table = tables.ChangeTable
    filterset = filtersets.ChangeFilterSet
    filterset_form = forms.ChangeFilterForm


def checklist_context(change, user):
    phases = OrderedDict()
    items = list(change.checklist.select_related('done_by'))
    failed = [i for i in items if i.status == ChecklistItemStatusChoices.FAILED]
    blocked = workflow.failures_by_item(items)
    for item in items:
        item.can_update = workflow.can_update_item(item, user) and not blocked[item.pk]
        phases.setdefault(item.phase, []).append(item)
    complete = sum(1 for i in items if i.is_complete)
    return {
        # failed checks of the stage in progress: they stop it (a verifier's failure stays after a send back)
        'failed_items': [f for f in failed if (change.status, f.performer) in (
            (ChangeStatus.EXECUTING, PerformerChoices.EXECUTOR), (ChangeStatus.VERIFYING, PerformerChoices.VERIFIER))],
        'phases': phases,
        'checklist_total': len(items),
        'checklist_complete': complete,
        'item_status_choices': ChecklistItemStatusChoices,
    }


def branch_context(change, user):
    if not branching.branching_installed():
        return {}
    branch = change.branch
    context = {
        'branching': True,
        'branch': branch,
        'can_manage_branch': workflow.can_manage_branch(change, user),
        'branch_merged': branch is not None and branch.status in branching.BRANCH_MERGED,
    }
    if branch is not None and branch.ready:
        context['branch_pending'] = branch.get_unmerged_changes().count()
    if context['can_manage_branch'] and branch is None:
        linked = Change.objects.exclude(branch_pk=None).values_list('branch_pk', flat=True)
        context['available_branches'] = branching.Branch.objects.exclude(
            status__in=branching.BRANCH_MERGED).exclude(pk__in=linked).order_by('name')
    return context


def disks_context(change, user):
    question = vm_disks.disk_question(change)
    rows = vm_disks.disk_rows(change)
    if question is None or not rows or not branching.branching_installed():
        return {}
    context = {'disk_lines': answers.table_lines(question, rows), 'disk_problem': None}
    try:
        branch = vm_disks.check_allowed(change, user)
    except (PermissionDenied, ValidationError) as exc:
        context['disk_problem'] = _error_text(exc)
        return context
    context['disk_vms'], context['disk_vms_created'] = vm_disks.candidate_vms(change, branch)
    return context


def answer_sections(change, filled_by=QuestionFilledByChoices.REQUESTER):
    """
    [(section, [(code, label, display value)])] of one side's answers, in question order;
    answers to removed questions at the end of the request.
    """
    sections, seen = {}, set()
    for q in change.template.questions.all():
        seen.add(q.code)
        if q.filled_by == filled_by and q.code in change.answers:
            text = answers.display(change.answers[q.code], q)
            if q.type == QuestionTypeChoices.VIRTUAL_MACHINE and isinstance(change.answers[q.code], dict) \
                    and change.answers[q.code].get('resources'):
                text += ' (' + _('at the request: {resources}').format(
                    resources=answers.resources_text(change.answers[q.code]['resources'])) + ')'
            sections.setdefault(q.section, []).append((q.code, q.label, text))
    rest = [(code, code, answers.display(v)) for code, v in change.answers.items() if code not in seen]
    if rest and filled_by == QuestionFilledByChoices.REQUESTER:
        sections[_('Other answers')] = rest
    return list(sections.items())


PRINT_MODES = ('full', 'request', 'worksheet')
WORKSHEET_MAX_CHOICES = 15  # longer lists get a blank line to write on


def worksheet_sections(change):
    """
    [(section, [entry])] of the executor's questions, for the paper worksheet. An entry is a dict
    with code, label, help_text, required, condition (shown when it depends on another executor
    answer, which only the person filling in the paper knows), value (already recorded answer) and,
    for a blank answer, how to draw it: choices (boxes to tick), table (columns, row labels) or lines.
    Questions hidden by the requester's answers are left out.
    """
    questions = list(change.template.questions.all())
    executor_codes = {q.code for q in questions if q.filled_by == QuestionFilledByChoices.EXECUTOR}
    stored = change.answers or {}
    sections = {}
    for q in questions:
        if q.filled_by != QuestionFilledByChoices.EXECUTOR:
            continue
        condition = ''
        if q.condition:
            ref = referenced_code(q.condition)
            if ref in executor_codes and stored.get(ref) in answers.EMPTY:
                condition = q.condition
            elif evaluate(q.condition, stored) is False:
                continue
        entry = {'code': q.code, 'label': q.label, 'help_text': q.help_text, 'required': q.required,
                 'condition': condition, 'multiple': q.type == QuestionTypeChoices.MULTISELECT}
        if stored.get(q.code) not in answers.EMPTY:
            entry['value'] = answers.display(stored[q.code], q)
        elif q.type == QuestionTypeChoices.TABLE:
            definition = q.table or {}
            count = max(int(definition.get('min_rows') or 0), 3)
            if definition.get('max_rows'):
                count = min(count, int(definition['max_rows']))
            entry['table'] = {
                'columns': [c.get('label') or c['name'] for c in definition.get('columns', []) if isinstance(c, dict)],
                'rows': answers.table_row_labels(definition, count),
            }
        elif q.type in (QuestionTypeChoices.SELECT, QuestionTypeChoices.MULTISELECT, QuestionTypeChoices.URGENCY):
            values = [str(label) for _value, label in LevelChoices] if q.type == QuestionTypeChoices.URGENCY \
                else q.get_choices()
            if len(values) <= WORKSHEET_MAX_CHOICES:
                entry['choices'] = values
            else:
                entry['lines'] = range(1)
        else:
            entry['lines'] = range(4 if q.type == QuestionTypeChoices.LONGTEXT else 1)
        sections.setdefault(q.section, []).append(entry)
    return list(sections.items())


def execution_context(change, user):
    has_questions = change.template.questions.filter(filled_by=QuestionFilledByChoices.EXECUTOR).exists()
    return {
        'execution_sections': answer_sections(change, QuestionFilledByChoices.EXECUTOR),
        'has_execution_questions': has_questions,
        'can_edit_execution_data': workflow.can_edit_execution_data(change, user),
        'missing_execution_data': answers.missing_execution_data(change)
        if has_questions and change.status in Change.EXECUTION_DATA_EDITABLE else [],
    }


@register_model_view(Change)
class ChangeView(MainSchemaMixin, generic.ObjectView):
    queryset = Change.objects.select_related('template', 'tenant', 'requester', 'assignee')

    def get_extra_context(self, request, instance):
        objects_table = tables.ChangeObjectTable(
            instance.linked_objects.select_related('object_type').prefetch_related('object'),
            exclude=('change', 'actions') if instance.is_final else ('change',),
        )
        return {
            **checklist_context(instance, request.user),
            **execution_context(instance, request.user),
            'answer_sections': answer_sections(instance),
            'transitions': workflow.available_transitions(instance, request.user),
            'can_clone': request.user.has_perm('netbox_change_workflow.add_change') and in_role(request.user, REQUESTER),
            'approvals': instance.approvals.select_related('approver'),
            'outcome_choices': ChangeOutcomeChoices,
            'executors': workflow.executors(instance),
            'objects_table': objects_table,
            **branch_context(instance, request.user),
            **disks_context(instance, request.user),
            **vm_resources.context(instance, request.user),
        }


@register_model_view(Change, 'print', path='print')
class ChangePrintView(MainSchemaMixin, generic.ObjectView):
    """
    Self-contained printable change, in three layouts (?mode=): the whole record for the archive
    (full, default), the request with its approvals for a signed paper copy (request), and the
    request plus a checklist to fill in by hand when the work is done offline (worksheet).
    """
    queryset = Change.objects.select_related('template', 'tenant', 'requester', 'assignee')
    template_name = 'netbox_change_workflow/change_print.html'

    def get_extra_context(self, request, instance):
        mode = request.GET.get('mode')
        mode = mode if mode in PRINT_MODES else 'full'
        return {
            'mode': mode,
            'worksheet_sections': worksheet_sections(instance) if mode == 'worksheet' else [],
            **checklist_context(instance, request.user),
            'approvals': instance.approvals.select_related('approver'),
            'linked_objects': instance.linked_objects.select_related('object_type'),
            'answer_sections': answer_sections(instance),
            'execution_sections': answer_sections(instance, QuestionFilledByChoices.EXECUTOR),
            'journal': JournalEntry.objects.filter(
                assigned_object_type=ContentType.objects.get_for_model(Change), assigned_object_id=instance.pk,
            ).select_related('created_by').order_by('created'),
            'now': timezone.now(),
        }


@register_model_view(Change, 'add', detail=False)
@register_model_view(Change, 'edit')
class ChangeEditView(MainSchemaMixin, generic.ObjectEditView):
    queryset = Change.objects.all()
    form = forms.ChangeForm

    # copied by "Clone": what the requester wrote, not what happened afterwards
    CLONE_FIELDS = ('template', 'change_type', 'tenant', 'ticket', 'assignee', 'urgency', 'impact', 'description',
                    'impact_analysis', 'implementation_plan', 'rollback_plan')

    def alter_object(self, obj, request, url_args, url_kwargs):
        if not obj.pk:
            obj.requester = request.user
            if source := self._clone_source(request):
                for name in self.CLONE_FIELDS:
                    setattr(obj, name, getattr(source, name))
                if not source.template.title_template:
                    obj.title = source.title
                requester_codes = set(source.template.questions.filter(
                    filled_by=QuestionFilledByChoices.REQUESTER).values_list('code', flat=True))
                obj.answers = {k: v for k, v in (source.answers or {}).items() if k in requester_codes}
                obj._clone_source = source
        return obj

    @staticmethod
    def _clone_source(request):
        """The change named by ?clone=<pk>, in any state, if the user may see it."""
        pk = request.GET.get('clone')
        if not pk or not str(pk).isdigit():
            return None
        return Change.objects.restrict(request.user, 'view').select_related('template').filter(pk=pk).first()

    def dispatch(self, request, *args, **kwargs):
        # Opening a request is reserved to the requester role (plugin config), on top of "add".
        if not kwargs.get('pk') and request.user.is_authenticated and not in_role(request.user, REQUESTER):
            raise PermissionDenied(_('Only the requester groups may open a change.'))
        return super().dispatch(request, *args, **kwargs)

    def get(self, request, *args, **kwargs):
        obj = self.get_object(**kwargs)
        if obj.pk and obj.is_final:
            messages.error(request, _('A change in a final state cannot be modified.'))
            return redirect(obj.get_absolute_url())
        return super().get(request, *args, **kwargs)


@register_model_view(Change, 'execution', path='execution-data')
class ChangeExecutionDataView(MainSchemaMixin, generic.ObjectEditView):
    """The executor's answers: allowed while executing, to whoever may execute the change."""
    queryset = Change.objects.select_related('template')
    form = forms.ExecutionDataForm
    template_name = 'netbox_change_workflow/change_execution.html'

    def get_required_permission(self):
        return 'netbox_change_workflow.execute_change'

    def get_object(self, **kwargs):
        obj = super().get_object(**kwargs)
        if not workflow.can_edit_execution_data(obj, self.request.user):
            raise PermissionDenied(_('Execution data can be recorded only while the change is being executed, by '
                                     'whoever may execute it.'))
        return obj

    def get_return_url(self, request, obj=None):
        return obj.get_absolute_url() if obj is not None else super().get_return_url(request, obj)


@register_model_view(Change, 'delete')
class ChangeDeleteView(MainSchemaMixin, generic.ObjectDeleteView):
    queryset = Change.objects.all()


@register_model_view(Change, 'transition', path='transition')
class ChangeTransitionView(MainSchemaMixin, View):
    """POST only: apply a workflow transition."""

    def post(self, request, pk):
        change = get_object_or_404(Change.objects.restrict(request.user, 'view'), pk=pk)
        try:
            workflow.transition(
                change,
                request.POST.get('transition', ''),
                request.user,
                comment=request.POST.get('comment', ''),
                outcome=request.POST.get('outcome', ''),
                closure_summary=request.POST.get('closure_summary', ''),
            )
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, _error_text(exc))
        else:
            messages.success(request, _('Change updated.'))
        return redirect(change.get_absolute_url())


class ChecklistItemUpdateView(MainSchemaMixin, View):
    """POST only: update one checklist item. Returns the item partial for HTMX requests."""

    def post(self, request, pk):
        item = get_object_or_404(
            ChecklistItem.objects.select_related('change').filter(
                change__in=Change.objects.restrict(request.user, 'view')
            ),
            pk=pk,
        )
        error = None
        try:
            item = workflow.update_checklist_item(
                item,
                request.user,
                status=request.POST.get('status', ''),
                evidence=request.POST.get('evidence', ''),
                na_reason=request.POST.get('na_reason', ''),
            )
        except (PermissionDenied, ValidationError) as exc:
            error = _error_text(exc)

        if request.htmx:
            item.refresh_from_db()
            item.can_update = workflow.can_update_item(item, request.user)
            context = checklist_context(item.change, request.user)
            return render(request, 'netbox_change_workflow/inc/checklist_item.html', {
                **context,
                'item': item,
                'error': error,
                'oob_progress': True,
            })
        if error:
            messages.error(request, error)
        return redirect(item.change.get_absolute_url())


#
# Objects linked to changes
#

@register_model_view(ChangeObject, 'list', path='', detail=False)
class ChangeObjectListView(MainSchemaMixin, generic.ObjectListView):
    queryset = ChangeObject.objects.select_related('change', 'object_type')
    actions = (AddObject, BulkExport, BulkEdit, BulkDelete)
    table = tables.ChangeObjectTable
    filterset = filtersets.ChangeObjectFilterSet
    filterset_form = forms.ChangeObjectFilterForm


@register_model_view(ChangeObject, 'add', detail=False)
@register_model_view(ChangeObject, 'edit')
class ChangeObjectEditView(MainSchemaMixin, generic.ObjectEditView):
    queryset = ChangeObject.objects.all()
    form = forms.ChangeObjectForm


@register_model_view(ChangeObject, 'delete')
class ChangeObjectDeleteView(MainSchemaMixin, generic.ObjectDeleteView):
    queryset = ChangeObject.objects.all()

    def post(self, request, *args, **kwargs):
        obj = self.get_object(**kwargs)
        if obj.change.is_final:
            messages.error(request, _('Objects of a change in a final state cannot be unlinked.'))
            return redirect(obj.change.get_absolute_url())
        return super().post(request, *args, **kwargs)


@register_model_view(ChangeObject, 'bulk_edit', path='edit', detail=False)
class ChangeObjectBulkEditView(MainSchemaMixin, generic.BulkEditView):
    queryset = ChangeObject.objects.all()
    filterset = filtersets.ChangeObjectFilterSet
    table = tables.ChangeObjectTable
    form = forms.ChangeObjectBulkEditForm


@register_model_view(ChangeObject, 'bulk_delete', path='delete', detail=False)
class ChangeObjectBulkDeleteView(MainSchemaMixin, generic.BulkDeleteView):
    queryset = ChangeObject.objects.all()
    filterset = filtersets.ChangeObjectFilterSet
    table = tables.ChangeObjectTable


#
# Choice lists
#

@register_model_view(EvidenceValidator, 'list', path='', detail=False)
class EvidenceValidatorListView(MainSchemaMixin, generic.ObjectListView):
    queryset = EvidenceValidator.objects.all()
    template_name = 'netbox_change_workflow/evidencevalidator_list.html'
    actions = CONFIG_ACTIONS
    table = tables.EvidenceValidatorTable
    filterset = filtersets.EvidenceValidatorFilterSet
    filterset_form = forms.EvidenceValidatorFilterForm

    def get_extra_context(self, request):
        from . import validators
        defined = set(EvidenceValidator.objects.values_list('name', flat=True))
        return {'configured_validators': sorted(set(validators.configured()) - defined)}


@register_model_view(EvidenceValidator)
class EvidenceValidatorView(MainSchemaMixin, generic.ObjectView):
    queryset = EvidenceValidator.objects.all()

    def get_extra_context(self, request, instance):
        return {'items': ChecklistTemplateItem.objects.filter(evidence_validator=instance.name)
                .select_related('template')}


@register_model_view(EvidenceValidator, 'add', detail=False)
@register_model_view(EvidenceValidator, 'edit')
class EvidenceValidatorEditView(MainSchemaMixin, generic.ObjectEditView):
    queryset = EvidenceValidator.objects.all()
    form = forms.EvidenceValidatorForm


@register_model_view(EvidenceValidator, 'delete')
class EvidenceValidatorDeleteView(MainSchemaMixin, generic.ObjectDeleteView):
    queryset = EvidenceValidator.objects.all()


@register_model_view(EvidenceValidator, 'bulk_import', path='import', detail=False)
class EvidenceValidatorBulkImportView(MainSchemaMixin, generic.BulkImportView):
    queryset = EvidenceValidator.objects.all()
    model_form = forms.EvidenceValidatorImportForm


@register_model_view(EvidenceValidator, 'bulk_edit', path='edit', detail=False)
class EvidenceValidatorBulkEditView(MainSchemaMixin, generic.BulkEditView):
    queryset = EvidenceValidator.objects.all()
    filterset = filtersets.EvidenceValidatorFilterSet
    table = tables.EvidenceValidatorTable
    form = forms.EvidenceValidatorBulkEditForm


@register_model_view(EvidenceValidator, 'bulk_delete', path='delete', detail=False)
class EvidenceValidatorBulkDeleteView(MainSchemaMixin, generic.BulkDeleteView):
    queryset = EvidenceValidator.objects.all()
    filterset = filtersets.EvidenceValidatorFilterSet
    table = tables.EvidenceValidatorTable


@register_model_view(ChoiceList, 'list', path='', detail=False)
class ChoiceListListView(MainSchemaMixin, generic.ObjectListView):
    queryset = ChoiceList.objects.all()
    actions = CONFIG_ACTIONS
    table = tables.ChoiceListTable
    filterset = filtersets.ChoiceListFilterSet
    filterset_form = forms.ChoiceListFilterForm


@register_model_view(ChoiceList)
class ChoiceListView(MainSchemaMixin, generic.ObjectView):
    queryset = ChoiceList.objects.all()

    def get_extra_context(self, request, instance):
        items_table = tables.ChoiceListItemTable(instance.items.all(), exclude=('choice_list',))
        items_table.configure(request)
        return {'items_table': items_table, 'questions': instance.questions.select_related('template')}


@register_model_view(ChoiceList, 'add', detail=False)
@register_model_view(ChoiceList, 'edit')
class ChoiceListEditView(MainSchemaMixin, generic.ObjectEditView):
    queryset = ChoiceList.objects.all()
    form = forms.ChoiceListForm


@register_model_view(ChoiceList, 'delete')
class ChoiceListDeleteView(MainSchemaMixin, generic.ObjectDeleteView):
    queryset = ChoiceList.objects.all()


@register_model_view(ChoiceList, 'bulk_import', path='import', detail=False)
class ChoiceListBulkImportView(MainSchemaMixin, generic.BulkImportView):
    queryset = ChoiceList.objects.all()
    model_form = forms.ChoiceListImportForm


@register_model_view(ChoiceList, 'bulk_edit', path='edit', detail=False)
class ChoiceListBulkEditView(MainSchemaMixin, generic.BulkEditView):
    queryset = ChoiceList.objects.all()
    filterset = filtersets.ChoiceListFilterSet
    table = tables.ChoiceListTable
    form = forms.ChoiceListBulkEditForm


@register_model_view(ChoiceList, 'bulk_delete', path='delete', detail=False)
class ChoiceListBulkDeleteView(MainSchemaMixin, generic.BulkDeleteView):
    queryset = ChoiceList.objects.all()
    filterset = filtersets.ChoiceListFilterSet
    table = tables.ChoiceListTable


@register_model_view(ChoiceListItem, 'add', detail=False)
@register_model_view(ChoiceListItem, 'edit')
class ChoiceListItemEditView(MainSchemaMixin, generic.ObjectEditView):
    queryset = ChoiceListItem.objects.all()
    form = forms.ChoiceListItemForm


@register_model_view(ChoiceListItem, 'delete')
class ChoiceListItemDeleteView(MainSchemaMixin, generic.ObjectDeleteView):
    queryset = ChoiceListItem.objects.all()


@register_model_view(ChoiceListItem, 'list', path='', detail=False)
class ChoiceListItemListView(MainSchemaMixin, generic.ObjectListView):
    queryset = ChoiceListItem.objects.select_related('choice_list')
    table = tables.ChoiceListItemTable
    filterset = filtersets.ChoiceListItemFilterSet
    filterset_form = forms.ChoiceListItemFilterForm
    actions = CONFIG_ACTIONS


@register_model_view(ChoiceListItem, 'bulk_import', path='import', detail=False)
class ChoiceListItemBulkImportView(MainSchemaMixin, generic.BulkImportView):
    queryset = ChoiceListItem.objects.all()
    model_form = forms.ChoiceListItemImportForm


@register_model_view(ChoiceListItem, 'bulk_edit', path='edit', detail=False)
class ChoiceListItemBulkEditView(MainSchemaMixin, generic.BulkEditView):
    queryset = ChoiceListItem.objects.all()
    filterset = filtersets.ChoiceListItemFilterSet
    table = tables.ChoiceListItemTable
    form = forms.ChoiceListItemBulkEditForm


@register_model_view(ChoiceListItem, 'bulk_delete', path='delete', detail=False)
class ChoiceListItemBulkDeleteView(MainSchemaMixin, generic.BulkDeleteView):
    queryset = ChoiceListItem.objects.all()
    filterset = filtersets.ChoiceListItemFilterSet
    table = tables.ChoiceListItemTable


#
# Template questions
#

@register_model_view(TemplateQuestion, 'list', path='', detail=False)
class TemplateQuestionListView(MainSchemaMixin, generic.ObjectListView):
    queryset = TemplateQuestion.objects.select_related('template', 'choice_list')
    actions = CONFIG_ACTIONS
    table = tables.TemplateQuestionTable
    filterset = filtersets.TemplateQuestionFilterSet
    filterset_form = forms.TemplateQuestionFilterForm


@register_model_view(TemplateQuestion, 'add', detail=False)
@register_model_view(TemplateQuestion, 'edit')
class TemplateQuestionEditView(MainSchemaMixin, generic.ObjectEditView):
    queryset = TemplateQuestion.objects.all()
    form = forms.TemplateQuestionForm


@register_model_view(TemplateQuestion, 'delete')
class TemplateQuestionDeleteView(MainSchemaMixin, generic.ObjectDeleteView):
    queryset = TemplateQuestion.objects.all()


@register_model_view(TemplateQuestion, 'bulk_import', path='import', detail=False)
class TemplateQuestionBulkImportView(MainSchemaMixin, generic.BulkImportView):
    queryset = TemplateQuestion.objects.all()
    model_form = forms.TemplateQuestionImportForm


@register_model_view(TemplateQuestion, 'bulk_edit', path='edit', detail=False)
class TemplateQuestionBulkEditView(MainSchemaMixin, generic.BulkEditView):
    queryset = TemplateQuestion.objects.all()
    filterset = filtersets.TemplateQuestionFilterSet
    table = tables.TemplateQuestionTable
    form = forms.TemplateQuestionBulkEditForm


@register_model_view(TemplateQuestion, 'bulk_delete', path='delete', detail=False)
class TemplateQuestionBulkDeleteView(MainSchemaMixin, generic.BulkDeleteView):
    queryset = TemplateQuestion.objects.all()
    filterset = filtersets.TemplateQuestionFilterSet
    table = tables.TemplateQuestionTable


@register_model_view(Change, 'branch', path='branch')
class ChangeBranchView(MainSchemaMixin, View):
    """POST only: create, link or unlink the branch of a change."""

    def post(self, request, pk):
        change = get_object_or_404(Change.objects.restrict(request.user, 'view'), pk=pk)
        action = request.POST.get('action', '')
        branch = branching.get_branch(request.POST.get('branch')) if action == 'link' else None
        try:
            workflow.set_branch(change, request.user, action, branch)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, _error_text(exc))
        else:
            messages.success(request, _('Change updated.'))
        return redirect(change.get_absolute_url())


@register_model_view(Change, 'disks', path='disks')
class ChangeDisksView(MainSchemaMixin, View):
    """POST only: create the disks of a VM (inside the change's branch) from the request."""

    def post(self, request, pk):
        change = get_object_or_404(Change.objects.restrict(request.user, 'view'), pk=pk)
        try:
            created, skipped = vm_disks.create_disks(change, request.user, request.POST.get('virtual_machine'))
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, _error_text(exc))
        else:
            messages.success(request, _('Disks created: {created}; already present: {skipped}.').format(
                created=len(created), skipped=len(skipped)))
        return redirect(change.get_absolute_url())


@register_model_view(Change, 'resources', path='resources')
class ChangeResourcesView(MainSchemaMixin, View):
    """POST only: apply the requested resources of the VM inside the change's branch."""

    def post(self, request, pk):
        change = get_object_or_404(Change.objects.restrict(request.user, 'view'), pk=pk)
        try:
            done = vm_resources.apply(change, request.user)
        except (PermissionDenied, ValidationError) as exc:
            messages.error(request, _error_text(exc))
        else:
            if done:
                messages.success(request, _('Applied in the branch: {done}.').format(done='; '.join(done)))
            else:
                messages.info(request, _('Nothing to apply: the branch already has the requested resources.'))
        return redirect(change.get_absolute_url())
