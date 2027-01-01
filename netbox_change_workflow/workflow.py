# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Change state machine.

Every state change goes through transition(); checklist updates go through
update_checklist_item(). Both check permissions (NetBox ObjectPermissions,
constraints included), evaluate guards, write the change inside a transaction
and record a journal entry, always against the main schema.
"""
import re
from dataclasses import dataclass, field

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from extras.choices import JournalEntryKindChoices
from extras.models import JournalEntry

from . import applications, secret_filter, validators
from .branching import BRANCH_MERGED, Branch, change_of_branch, get_branch, main_schema
from .choices import (
    ApprovalDecisionChoices,
    BindingChoices,
    ChangeOutcomeChoices,
    PerformerChoices,
    QuestionFilledByChoices,
)
from .choices import (
    ChangeStatusChoices as S,
)
from .choices import (
    ChangeTypeChoices as T,
)
from .choices import (
    ChecklistItemStatusChoices as I,
)
from .constants import LINKABLE_MODELS
from .models import Approval, Change, ChangeObject, ChecklistItem
from .notifications import notify_transition
from .roles import ACTION_ROLE, in_role

APP = 'netbox_change_workflow'


@dataclass(frozen=True)
class Transition:
    name: str
    label: str
    target: object              # status; None: no state change (late approval); callable(change) -> status
    permission: str             # action of the ObjectPermission on Change
    sources: tuple = ()
    color: str = 'primary'
    comment_required: bool = False
    types: tuple = (T.NORMAL, T.STANDARD, T.EMERGENCY)
    extra_fields: tuple = field(default=())
    actions: object = None      # callable(change) -> actions, any of which allows it; default (permission,)

    def allowed_actions(self, change):
        return self.actions(change) if self.actions else (self.permission,)


def _reopen_target(change):
    """The status the change had before becoming final; for older records, a safe guess."""
    if change.reopen_status and change.reopen_status not in S.FINAL:
        return change.reopen_status
    return {S.CLOSED: S.VERIFYING, S.CANCELLED: S.DRAFT}.get(change.status, S.REQUESTED)


def _reject_actions(change):
    """
    Who may reject, by stage: approvers always; at the request, executors too when no approval is
    due (standard and emergency changes); once approved, whoever works on the stage in progress.
    """
    if change.status == S.REQUESTED:
        return ('approve',) if change.change_type == T.NORMAL else ('approve', 'execute')
    return ('approve', 'verify' if change.status == S.VERIFYING else 'execute')


TRANSITIONS = {t.name: t for t in (
    Transition('submit', _('Submit'), S.REQUESTED, 'change', (S.DRAFT,)),
    Transition('approve', _('Approve'), S.APPROVED, 'approve', (S.REQUESTED,), 'green',
               types=(T.NORMAL,)),
    # Any stage after the request can be stopped at once, with the reason only.
    Transition('reject', _('Reject'), S.REJECTED, 'approve',
               (S.REQUESTED, S.APPROVED, S.EXECUTING, S.SUSPENDED, S.VERIFYING), 'red', comment_required=True, actions=_reject_actions),
    # Emergency changes start at once and are approved afterwards, before closure.
    Transition('approve_late', _('Approve (retroactive)'), None, 'approve',
               (S.REQUESTED, S.EXECUTING, S.SUSPENDED, S.VERIFYING), 'green', types=(T.EMERGENCY,)),
    Transition('start', _('Start'), S.EXECUTING, 'execute', (S.APPROVED,), 'orange',
               types=(T.NORMAL,)),
    Transition('start_preauthorized', _('Start'), S.EXECUTING, 'execute', (S.REQUESTED,), 'orange',
               types=(T.STANDARD, T.EMERGENCY)),
    # Work done in stages: what is done can be merged, the rest waits.
    Transition('suspend', _('Suspend'), S.SUSPENDED, 'execute', (S.EXECUTING,), 'yellow', comment_required=True),
    Transition('resume', _('Resume'), S.EXECUTING, 'execute', (S.SUSPENDED,), 'orange'),
    Transition('to_verification', _('Send to verification'), S.VERIFYING, 'execute', (S.EXECUTING,), 'purple'),
    Transition('send_back', _('Send back'), S.EXECUTING, 'verify', (S.VERIFYING,), 'yellow',
               comment_required=True),
    Transition('close', _('Close'), S.CLOSED, 'verify', (S.VERIFYING,), 'green',
               extra_fields=('outcome', 'closure_summary')),
    Transition('cancel', _('Cancel'), S.CANCELLED, 'change', (S.DRAFT, S.REQUESTED, S.APPROVED), 'secondary',
               comment_required=True),
    # A final change can be reopened, with a reason, by verifiers and administrators (superusers):
    # back to the status it had before becoming final.
    Transition('reopen', _('Reopen'), _reopen_target, 'verify', S.FINAL, 'yellow', comment_required=True),
)}


def has_action(user, action, change):
    """ObjectPermission action on the change, plus membership of the role's groups (plugin config)."""
    return user.has_perm(f'{APP}.{action}_change', obj=change) and in_role(user, ACTION_ROLE[action])


def may(user, t, change):
    return any(has_action(user, action, change) for action in t.allowed_actions(change))


def available_transitions(change, user):
    """Transitions the user may attempt now (guards are evaluated on execution)."""
    return [
        t for t in TRANSITIONS.values()
        if change.status in t.sources and change.change_type in t.types and may(user, t, change)
    ]


# ---------------------------------------------------------------- guards

def _guard_submit(change, user, data):
    if not change.title.strip():
        raise ValidationError(_('A title is required.'))


def _guard_approve_late(change, user, data):
    if change.approvals.filter(decision=ApprovalDecisionChoices.APPROVED).exists():
        raise ValidationError(_('This change has already been approved.'))


def _guard_to_verification(change, user, data):
    problems = []
    for item in change.checklist.filter(performer=PerformerChoices.EXECUTOR):
        if item.is_open:
            problems.append(f'{item.code} {item.title}')
    if problems:
        raise ValidationError(
            _('Checklist items not completed (done or N/A): {items}').format(items='; '.join(problems))
        )
    from .answers import missing_execution_data
    if missing := missing_execution_data(change):
        raise ValidationError(_('Execution data missing: {questions}').format(
            questions='; '.join(f'{q.code} {q.label}' for q in missing)))
    for pk in filter(None, [change.branch_pk, *(b['id'] for b in change.merged_branches)]):
        branch = get_branch(pk)
        if branch is not None and branch.status not in BRANCH_MERGED:
            raise ValidationError(_('The branch "{name}" has not been merged yet.').format(name=branch.name))
    for item in change.checklist.filter(status=I.DONE).exclude(evidence_validator=''):
        try:
            validators.validate(item.evidence_validator, item.evidence)
        except ValidationError as exc:
            raise ValidationError(f'{item.code} {item.title}: {" ".join(exc.messages)}')


def executors(change):
    return set(
        change.checklist.filter(performer=PerformerChoices.EXECUTOR, done_by__isnull=False)
        .values_list('done_by_id', flat=True)
    )


def _guard_verifier(change, user, data):
    # Four-eyes principle: whoever executed checklist items cannot verify the change.
    if user.pk in executors(change):
        raise ValidationError(_('The verifier must be different from the executor.'))


def _guard_close(change, user, data):
    _guard_verifier(change, user, data)
    pending = [
        f'{i.code} {i.title}' for i in change.checklist.filter(performer=PerformerChoices.VERIFIER)
        if i.is_open
    ]
    if pending:
        raise ValidationError(
            _('Verification items not completed: {items}').format(items='; '.join(pending))
        )
    if data.get('outcome') not in ChangeOutcomeChoices.values():
        raise ValidationError(_('An outcome is required.'))
    if not (data.get('closure_summary') or '').strip():
        raise ValidationError(_('A closure summary is required.'))
    if change.change_type == T.EMERGENCY and not change.approvals.filter(
        decision=ApprovalDecisionChoices.APPROVED
    ).exists():
        raise ValidationError(_('An emergency change must be approved before it can be closed.'))


GUARDS = {
    'submit': _guard_submit,
    'approve_late': _guard_approve_late,
    'to_verification': _guard_to_verification,
    'send_back': _guard_verifier,
    'close': _guard_close,
}


# ---------------------------------------------------------------- actions

def _journal(change, user, text, kind=JournalEntryKindChoices.KIND_INFO):
    entry = JournalEntry(assigned_object=change, created_by=user, kind=kind, comments=text)
    entry.full_clean()
    entry.save()


def transition(change, name, user, comment='', **data):
    """Apply a transition. Raises PermissionDenied or ValidationError."""
    t = TRANSITIONS.get(name)
    if t is None:
        raise ValidationError(_('Unknown transition: {name}').format(name=name))

    with main_schema(), transaction.atomic():
        change = Change.objects.select_for_update().get(pk=change.pk)
        if not may(user, t, change):
            raise PermissionDenied(_('You are not allowed to perform "{label}" on this change.').format(label=t.label))
        if change.status not in t.sources or change.change_type not in t.types:
            raise ValidationError(
                _('"{label}" is not possible in state "{state}".').format(
                    label=t.label, state=change.get_status_display()
                )
            )
        comment = (comment or '').strip()
        secret_filter.check(comment)
        secret_filter.check(data.get('closure_summary') or '')
        if t.comment_required and not comment:
            raise ValidationError(_('A comment is required for "{label}".').format(label=t.label))
        if guard := GUARDS.get(name):
            guard(change, user, data)

        change.snapshot()
        old_status = change.get_status_display()
        target = t.target(change) if callable(t.target) else t.target

        # A rejection is an approval decision only at the request, by an approver; later it is in the journal.
        if name in ('approve', 'approve_late') or (
                name == 'reject' and change.status == S.REQUESTED and has_action(user, 'approve', change)):
            Approval.objects.create(
                change=change,
                approver=user,
                decision=ApprovalDecisionChoices.REJECTED if name == 'reject' else ApprovalDecisionChoices.APPROVED,
                comment=comment,
            )
        # Who approves the change approves its new applications too; a standard change is approved beforehand.
        added = applications.add_proposed(change) if name in ('approve', 'approve_late') or (
            name == 'start_preauthorized' and change.change_type == T.STANDARD) else []
        if name == 'close':
            change.outcome = data['outcome']
            change.closure_summary = data['closure_summary'].strip()
        previous_closure = ''
        if name == 'reopen':
            # the closure belongs to the journal from now on: the reopened change has none
            if change.outcome or change.closure_summary:
                previous_closure = f'{change.get_outcome_display()}: {change.closure_summary}'.strip(': ')
            change.outcome, change.closure_summary, change.reopen_status = '', '', ''
        elif target in S.FINAL:
            change.reopen_status = change.status
        if target:
            change.status = target
        change.save()
        if name == 'close':
            added += [_('Application installed: {installation}').format(installation=i)
                      for i in applications.record_installations(change)]

        if target:
            text = f'**{t.label}**: {old_status} → {change.get_status_display()}'
        else:
            text = f'**{t.label}**'
        if comment:
            text += f'\n\n{comment}'
        if added:
            text += '\n\n' + '\n'.join(f'- {line}' for line in added)
        if previous_closure:
            text += '\n\n' + _('Previous closure: {closure}').format(closure=previous_closure)
        kind = {
            'reject': JournalEntryKindChoices.KIND_DANGER,
            'send_back': JournalEntryKindChoices.KIND_WARNING,
            'cancel': JournalEntryKindChoices.KIND_WARNING,
            'reopen': JournalEntryKindChoices.KIND_WARNING,
            'close': JournalEntryKindChoices.KIND_SUCCESS
            if data.get('outcome') == ChangeOutcomeChoices.SUCCESS else JournalEntryKindChoices.KIND_DANGER,
        }.get(name, JournalEntryKindChoices.KIND_INFO)
        _journal(change, user, text, kind)
        notify_transition(change, name, user, executors=executors(change), comment=comment)
        return change


def can_edit_execution_data(change, user):
    return change.status in change.EXECUTION_DATA_EDITABLE and has_action(user, 'execute', change) \
        and change.template.questions.filter(filled_by=QuestionFilledByChoices.EXECUTOR).exists()


def can_update_item(item, user):
    change = item.change
    if item.performer == PerformerChoices.EXECUTOR:
        return change.status == S.EXECUTING and has_action(user, 'execute', change)
    return change.status == S.VERIFYING and has_action(user, 'verify', change)


def failures_by_item(items):
    """
    {item pk: failed items of earlier phases} for the checklist `items` (in checklist order).
    A failed check stops the following phases, not its own: within a phase the items can be
    done in any order. Phases are ordered by their first item. Optional and deferrable items stop
    nothing.
    """
    rank, result = {}, {}
    for item in items:
        rank.setdefault(item.phase, len(rank))
    for item in items:
        result[item.pk] = [f for f in items if f.status == I.FAILED and f.is_open
                           and f.binding != BindingChoices.DEFERRABLE and rank[f.phase] < rank[item.phase]]
    return result


def locks_by_item(change, items):
    """
    {item pk: [labels of what it waits for]} for the checklist `items` (in checklist order):
    earlier binding items of the same performer still open, and the items and questions named by
    "depends on". Codes that the change does not have (disabled items, removed questions) and
    questions hidden by the answers do not count.
    """
    by_code = {i.code: i for i in items}
    questions = {}
    if any(i.depends_on for i in items):
        from .answers import EMPTY, visible
        answers = change.answers or {}
        questions = {q.code: q for q in visible(list(change.template.questions.all()), answers)
                     if answers.get(q.code) in EMPTY}
    result, binding = {}, {}
    for item in items:
        waiting = list(binding.setdefault(item.performer, []))
        for code in item.dependencies:
            needed = by_code.get(code)
            if needed is not None and not needed.is_complete and needed not in waiting:
                waiting.append(needed)
            elif needed is None and code in questions:
                waiting.append(questions[code])
        result[item.pk] = [str(w) for w in waiting]
        if item.is_open and item.binding in BindingChoices.LOCKING:
            binding[item.performer].append(item)
    return result


def update_checklist_item(item, user, status, evidence='', na_reason='', deferred_until=None):
    """Set the state of a checklist item. Raises PermissionDenied or ValidationError."""
    if status not in I.values():
        raise ValidationError(_('Invalid status.'))
    evidence = (evidence or '').strip()
    na_reason = (na_reason or '').strip()

    with main_schema(), transaction.atomic():
        item = ChecklistItem.objects.select_for_update().select_related('change').get(pk=item.pk)
        if not can_update_item(item, user):
            raise PermissionDenied(_('This checklist item cannot be updated now by you.'))
        items = list(item.change.checklist.all())
        if failed := failures_by_item(items)[item.pk]:
            raise ValidationError(_(
                'Checklist item failed in an earlier phase: {items}. The next phases are blocked: reject the '
                'change, or correct that item if it was marked by mistake.').format(items='; '.join(f'{i.code} {i.title}' for i in failed)))
        # what waits cannot be carried out yet; it can still be set aside (not applicable, deferred)
        if status in (I.DONE, I.FAILED) and (waiting := locks_by_item(item.change, items)[item.pk]):
            raise ValidationError(_('To complete first: {items}.').format(items='; '.join(waiting)))
        if status == I.DEFERRED:
            if item.binding != BindingChoices.DEFERRABLE:
                raise ValidationError(_('This item cannot be deferred.'))
            if not na_reason:
                raise ValidationError(_('A reason is required to defer this item.'))
        if status == I.NOT_APPLICABLE and item.binding == BindingChoices.HARD:
            raise ValidationError(_('This item is binding: it cannot be marked as not applicable.'))
        if status == I.DONE and item.evidence_required and not evidence:
            raise ValidationError(_('Evidence is required to mark this item as done.'))
        if status == I.DONE:
            validators.validate(item.evidence_validator, evidence)
        secret_filter.check(evidence)
        secret_filter.check(na_reason)
        if status == I.NOT_APPLICABLE and not na_reason:
            raise ValidationError(_('A reason is required to mark this item as not applicable.'))
        if (
            item.performer == PerformerChoices.VERIFIER
            and status != I.TODO
            and user.pk in executors(item.change)
        ):
            raise ValidationError(_('The verifier must be different from the executor.'))

        item.snapshot()
        item.status = status
        item.evidence = evidence if status == I.DONE else item.evidence
        item.na_reason = na_reason if status in (I.NOT_APPLICABLE, I.DEFERRED) else ''
        item.deferred_until = deferred_until if status == I.DEFERRED else None
        item.auto_na = False
        if status == I.TODO:
            item.done_by = None
            item.done_at = None
        else:
            item.done_by = user
            item.done_at = timezone.now()
        item.full_clean()
        item.save()
        return item


# ---------------------------------------------------------------- branch (netbox-branching)

# A branch can be attached while the change is prepared, approved or executed; merging it is
# allowed while the change is executing or suspended (preaction check in branching.py). Once it is
# merged, a further one can follow for the rest of the work.
BRANCH_STATES = (S.DRAFT, S.REQUESTED, S.APPROVED, S.EXECUTING)


def can_manage_branch(change, user):
    if Branch is None or change.status not in BRANCH_STATES:
        return False
    action = 'change' if change.status in (S.DRAFT, S.REQUESTED) and not has_action(user, 'execute', change) \
        else 'execute'
    return has_action(user, action, change)


def branch_slug(change, number=1):
    """ "chg-000012-new-vm"; the following branches of the change are "chg-000012-2-new-vm"… """
    words = re.sub(r'[^a-z0-9]+', '-', change.title.lower()).strip('-')
    prefix = f'chg-{change.pk:06d}' + (f'-{number}' if number > 1 else '')
    return f'{prefix}-{words}'[:100].rstrip('-')


def set_branch(change, user, action, branch=None):
    """action: "create" (new branch named after the change), "link" (existing branch) or "unlink"."""
    with main_schema(), transaction.atomic():
        change = Change.objects.select_for_update().get(pk=change.pk)
        if not can_manage_branch(change, user):
            raise PermissionDenied(_('You cannot change the branch of this change now.'))
        current = get_branch(change.branch_pk)
        change.snapshot()
        if action == 'unlink':
            if current is not None and current.status in BRANCH_MERGED:
                raise ValidationError(_('A merged branch cannot be unlinked.'))
            name, change.branch_pk, change.branch_name = change.branch_name, None, ''
            text = _('Branch unlinked: {name}').format(name=name)
        else:
            if current is not None and current.status not in BRANCH_MERGED:
                raise ValidationError(_('This change already has a branch.'))
            if current is not None and change.status != S.EXECUTING:
                raise ValidationError(_('A further branch can be added only while the change is being executed.'))
            if action == 'create':
                branch = Branch(name=branch_slug(change, len(change.merged_branches) + 2 if change.branch_pk else 1), owner=user,
                                description=f'{change.number} {change.title}'[:200])
                branch.full_clean()
                branch.save()  # provisioning runs as a background job
                text = _('Branch created: {name}').format(name=branch.name)
            elif action == 'link' and branch is not None:
                if branch.status in BRANCH_MERGED:
                    raise ValidationError(_('The branch has already been merged.'))
                if change_of_branch(branch.pk) not in (None, change):
                    raise ValidationError(_('The branch belongs to another change.'))
                text = _('Branch linked: {name}').format(name=branch.name)
            else:
                raise ValidationError(_('Unknown branch action.'))
            if change.branch_pk:  # merged (and possibly deleted since)
                change.merged_branches = [*change.merged_branches,
                                          {'id': change.branch_pk, 'name': change.branch_name}]
            change.branch_pk, change.branch_name = branch.pk, branch.name
        change.save()
        _journal(change, user, text)
        return change


def link_branch_objects(change, branch, user=None):
    """After the merge: link to the change the objects created, modified or removed in its branch."""
    from core.choices import ObjectChangeActionChoices as A

    from .choices import ChangeObjectRoleChoices as R
    linkable = set(LINKABLE_MODELS.values())
    found = {}
    for oc in branch.get_merged_changes().select_related('changed_object_type').order_by('time'):
        ct = oc.changed_object_type
        if (ct.app_label, ct.model) not in linkable:
            continue
        key = (ct.pk, oc.changed_object_id)
        previous = found.get(key)
        if oc.action == A.ACTION_CREATE:
            found[key] = (R.CREATED, oc.object_repr)
        elif oc.action == A.ACTION_DELETE:
            found[key] = None if previous and previous[0] == R.CREATED else (R.REMOVED, oc.object_repr)
        elif key not in found:
            found[key] = (R.MODIFIED, oc.object_repr)
    linked = 0
    for (ct_id, obj_id), value in found.items():
        if value is None:
            continue  # created and deleted inside the branch
        role, repr_ = value
        link, created = ChangeObject.objects.get_or_create(
            change=change, object_type_id=ct_id, object_id=obj_id,
            defaults={'role': role, 'object_repr': (repr_ or '')[:200]},
        )
        if not created and link.role == R.INVOLVED:
            # linked from the request (e.g. the VM to modify): now we know what happened to it
            link.snapshot()
            link.role = role
            link.save()
        linked += created
    lines = ['- ' + _('Application installed: {installation}').format(installation=i)
             for i in applications.record_installations(change)]
    installed = '\n\n' + '\n'.join(lines) if lines else ''
    _journal(change, user, _('Branch "{name}" merged: {count} objects linked to the change.').format(
        name=branch.name, count=linked) + installed, JournalEntryKindChoices.KIND_SUCCESS)
    return linked
