# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from collections import OrderedDict

from django.contrib import messages
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import PermissionDenied, ValidationError
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils.translation import gettext_lazy as _
from django.views.generic import View

from extras.models import JournalEntry
from netbox.views import generic
from utilities.views import register_model_view

from . import answers, branching, filtersets, forms, tables, vm_disks, workflow
from .branching import MainSchemaMixin
from .choices import ChangeOutcomeChoices, ChecklistItemStatusChoices
from .models import (
    Change,
    ChangeObject,
    ChangeTemplate,
    ChecklistItem,
    ChecklistTemplateItem,
    ChoiceList,
    ChoiceListItem,
    TemplateQuestion,
)
from .roles import REQUESTER, in_role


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


@register_model_view(ChangeTemplate, 'add', detail=False)
@register_model_view(ChangeTemplate, 'edit')
class ChangeTemplateEditView(MainSchemaMixin, generic.ObjectEditView):
    queryset = ChangeTemplate.objects.all()
    form = forms.ChangeTemplateForm


@register_model_view(ChangeTemplate, 'delete')
class ChangeTemplateDeleteView(MainSchemaMixin, generic.ObjectDeleteView):
    queryset = ChangeTemplate.objects.all()


#
# Checklist template items
#

@register_model_view(ChecklistTemplateItem, 'list', path='', detail=False)
class ChecklistTemplateItemListView(MainSchemaMixin, generic.ObjectListView):
    queryset = ChecklistTemplateItem.objects.select_related('template')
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


#
# Changes
#

@register_model_view(Change, 'list', path='', detail=False)
class ChangeListView(MainSchemaMixin, generic.ObjectListView):
    queryset = Change.objects.select_related('template', 'tenant', 'requester', 'assignee').prefetch_related('tags')
    table = tables.ChangeTable
    filterset = filtersets.ChangeFilterSet
    filterset_form = forms.ChangeFilterForm


def checklist_context(change, user):
    phases = OrderedDict()
    items = list(change.checklist.select_related('done_by'))
    for item in items:
        item.can_update = workflow.can_update_item(item, user)
        phases.setdefault(item.phase, []).append(item)
    complete = sum(1 for i in items if i.is_complete)
    return {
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


def answer_sections(change):
    """[(section, [(code, label, display value)])] in question order; answers to removed questions at the end."""
    sections, seen = {}, set()
    for q in change.template.questions.all():
        if q.code in change.answers:
            sections.setdefault(q.section, []).append((q.code, q.label, answers.display(change.answers[q.code], q)))
            seen.add(q.code)
    rest = [(code, code, answers.display(v)) for code, v in change.answers.items() if code not in seen]
    if rest:
        sections[_('Other answers')] = rest
    return list(sections.items())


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
            'answer_sections': answer_sections(instance),
            'transitions': workflow.available_transitions(instance, request.user),
            'approvals': instance.approvals.select_related('approver'),
            'outcome_choices': ChangeOutcomeChoices,
            'executors': workflow.executors(instance),
            'objects_table': objects_table,
            **branch_context(instance, request.user),
            **disks_context(instance, request.user),
        }


@register_model_view(Change, 'print', path='print')
class ChangePrintView(MainSchemaMixin, generic.ObjectView):
    """Self-contained printable record of the change, for audits."""
    queryset = Change.objects.select_related('template', 'tenant', 'requester', 'assignee')
    template_name = 'netbox_change_workflow/change_print.html'

    def get_extra_context(self, request, instance):
        return {
            **checklist_context(instance, request.user),
            'approvals': instance.approvals.select_related('approver'),
            'linked_objects': instance.linked_objects.select_related('object_type'),
            'answer_sections': answer_sections(instance),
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

    def alter_object(self, obj, request, url_args, url_kwargs):
        if not obj.pk:
            obj.requester = request.user
        return obj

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


#
# Choice lists
#

@register_model_view(ChoiceList, 'list', path='', detail=False)
class ChoiceListListView(MainSchemaMixin, generic.ObjectListView):
    queryset = ChoiceList.objects.all()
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


@register_model_view(ChoiceListItem, 'add', detail=False)
@register_model_view(ChoiceListItem, 'edit')
class ChoiceListItemEditView(MainSchemaMixin, generic.ObjectEditView):
    queryset = ChoiceListItem.objects.all()
    form = forms.ChoiceListItemForm


@register_model_view(ChoiceListItem, 'delete')
class ChoiceListItemDeleteView(MainSchemaMixin, generic.ObjectDeleteView):
    queryset = ChoiceListItem.objects.all()


#
# Template questions
#

@register_model_view(TemplateQuestion, 'list', path='', detail=False)
class TemplateQuestionListView(MainSchemaMixin, generic.ObjectListView):
    queryset = TemplateQuestion.objects.select_related('template', 'choice_list')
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
