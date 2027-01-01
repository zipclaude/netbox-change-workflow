# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
A change exported as PDF, in three layouts:

- request: the request with its approvals and linked objects, with signature lines, for a
  signed paper copy;
- worksheet: the request plus the executor's questions and the checklist as fillable fields
  (also printable and filled in by hand), for work done offline and copied into the change
  afterwards. Fields: "q.<code>" (as in the request form), "item.<code>.outcome" (radio:
  done, na, failed), "item.<code>.evidence", "item.<code>.by" ("." in item codes becomes "_");
- full: everything, journal included, for the archive.

Each export states the status of the change when it was made, who made it and when.
"""
from django.contrib.contenttypes.models import ContentType
from django.utils import timezone
from django.utils.translation import gettext as _
from reportlab.lib.units import cm
from reportlab.platypus import KeepTogether, Paragraph, Spacer

from . import answers
from .choices import (
    ApprovalDecisionChoices,
    BindingChoices,
    ChecklistItemStatusChoices,
    QuestionFilledByChoices,
    RequirementChoices,
)
from .conditions import evaluate, referenced_code
from .pdf_base import (
    STYLES,
    ChoiceGroup,
    TextField,
    attributes,
    document,
    heading,
    markdown,
    plain,
    question_flowables,
    signatures,
    t,
    table,
)

MODES = ('full', 'request', 'worksheet')


def kind_label(mode):
    return {'request': _('Request and approval'), 'worksheet': _('Execution worksheet')}.get(mode, _('Complete record'))


def _h2(text):
    return Paragraph(t(text), STYLES['h2'])


def _multiline(text):
    return Paragraph('<br/>'.join(t(line) for line in str(text or '').splitlines()) or '—', STYLES['cell'])


def _answers(sections):
    rows = []
    for section, entries in sections:
        rows.append([Paragraph(f'<b>{t(section)}</b>', STYLES['cell']), ''])
        rows += [[f'{code} {label}', _multiline(value)] for code, label, value in entries]
    return table(rows, [6 * cm, None], header=False) if rows else Paragraph('—', STYLES['note'])


def _change_attributes(change):
    planned = ' → '.join(timezone.localtime(d).strftime('%Y-%m-%d %H:%M') if d else '—'
                         for d in (change.planned_start, change.planned_end))
    pairs = [
        (_('Tenant'), str(change.tenant or '—')),
        (_('Ticket'), change.ticket or '—'),
        (_('Priority'), f'{change.get_priority_display()} ({_("urgency")} {change.get_urgency_display().lower()}, '
                        f'{_("impact")} {change.get_impact_display().lower()})'),
        (_('Requester'), str(change.requester)),
        (_('Assignee'), str(change.assignee or '—')),
        (_('Planned'), planned),
        (_('Created'), timezone.localtime(change.created).strftime('%Y-%m-%d %H:%M')),
        (_('Last updated'), timezone.localtime(change.last_updated).strftime('%Y-%m-%d %H:%M')),
    ]
    if change.branch_name:
        names = [*(b['name'] for b in change.merged_branches), change.branch_name]
        pairs.insert(2, (_('Branch'), ', '.join(names)))
    return attributes([(str(label), str(value)) for label, value in pairs])


def _plans(change):
    story = [_h2(_('Description'))] + markdown(change.description)
    for label, text in ((_('Impact analysis'), change.impact_analysis),
                        (_('Implementation plan'), change.implementation_plan),
                        (_('Rollback plan'), change.rollback_plan)):
        story += [Paragraph(t(label), STYLES['label'])] + markdown(text)
    return story


def _approvals(change):
    rows = [[_('Decision'), _('Approver'), _('Date'), _('Comment')]]
    rows += [[a.get_decision_display(), str(a.approver), timezone.localtime(a.created).strftime('%Y-%m-%d %H:%M'),
              _multiline(a.comment)] for a in change.approvals.select_related('approver')]
    return [_h2(_('Approvals')), table(rows,
                                       [3 * cm, 4 * cm, 3 * cm, None])]


def _objects(change):
    rows = [[_('Type'), _('Object'), _('Role')]]
    rows += [[str(link.object_type.name), link.object_repr, str(link.get_role_display())]
             for link in change.linked_objects.select_related('object_type')]
    if len(rows) == 1:
        return [_h2(_('Objects')), Paragraph('—', STYLES['note'])]
    return [_h2(_('Objects')), table(rows, [4 * cm, None, 3.5 * cm])]


def _when(item):
    return f'{item.done_by}\n{timezone.localtime(item.done_at).strftime("%Y-%m-%d %H:%M")}' if item.done_by else ''


def _recorded(item):
    if item.status == ChecklistItemStatusChoices.DEFERRED and item.deferred_until:
        return f'{item.na_reason}\n{_("Deferred until")} {item.deferred_until.isoformat()}'
    if item.status in (ChecklistItemStatusChoices.NOT_APPLICABLE, ChecklistItemStatusChoices.DEFERRED):
        return item.na_reason
    return item.evidence


def _rules(item):
    """ "Optional · Binding · depends on 3.1" for the worksheet """
    parts = []
    if item.requirement != RequirementChoices.MANDATORY:
        parts.append(str(item.get_requirement_display()))
    if item.binding != BindingChoices.NONE:
        parts.append(str(item.get_binding_display()))
    if item.depends_on:
        parts.append(f'{_("depends on")} {item.depends_on}')
    return ' · '.join(parts)


def _checklist_full(change):
    items = list(change.checklist.select_related('done_by'))
    done = sum(1 for i in items if i.is_complete)
    total = sum(1 for i in items if i.is_complete or i.is_open)
    story = [_h2(f'{_("Checklist")} ({done}/{total})')]
    phases = {}
    for item in items:
        phases.setdefault(item.phase, []).append(item)
    for phase, rows in phases.items():
        data = [[_('Code'), _('Item'), _('Status'), _('Evidence / reason'), _('By')]]
        data += [[item.code, item.title + (f' ({_("verifier")})' if item.performer == 'verifier' else ''),
                  str(item.get_status_display()), _multiline(_recorded(item)), _multiline(_when(item))]
                 for item in rows]
        # the heading of a phase never stays alone at the bottom of a page
        story.append(KeepTogether([Paragraph(t(phase), STYLES['label']),
                                   table(data, [1.5 * cm, 5 * cm, 2.2 * cm, None, 3.4 * cm])]))
    return story


def _field_code(code):
    return code.replace('.', '_')


def _checklist_worksheet(change):
    story = [_h2(_('Checklist')), Paragraph(t(_(
        'Tick the outcome of each item, write the evidence (or why it does not apply) and initial it. Items already '
        'recorded online are printed with their outcome.')), STYLES['note']), Spacer(1, 3)]
    outcomes = [(ChecklistItemStatusChoices.DONE, _('Done')), (ChecklistItemStatusChoices.NOT_APPLICABLE, _('N/A')),
                (ChecklistItemStatusChoices.FAILED, _('Failed'))]
    phases = {}
    for item in change.checklist.select_related('done_by'):
        phases.setdefault(item.phase, []).append(item)
    for phase, items in phases.items():
        data = [[_('Code'), _('Item'), _('Outcome'), _('Evidence / reason'), _('Initials, date')]]
        for item in items:
            name = f'item.{_field_code(item.code)}'
            title = [Paragraph(t(item.title) + (f' <i>({t(_("verifier"))})</i>' if item.performer == 'verifier'
                                                else ''), STYLES['cell'])]
            if rules := _rules(item):
                title.append(Paragraph(t(rules), STYLES['note']))
            if item.instructions:
                title += markdown(item.instructions, 'cell')
            if item.evidence_hint:
                title.append(Paragraph(f'{t(_("Expected evidence"))}: {t(item.evidence_hint)}' +
                                       (' *' if item.evidence_required else ''), STYLES['note']))
            if item.status in (ChecklistItemStatusChoices.TODO, ChecklistItemStatusChoices.DEFERRED):
                data.append([item.code, title,
                             ChoiceGroup(f'{name}.outcome', [str(label) for _v, label in outcomes],
                                         values=[v for v, _label in outcomes]),
                             TextField(f'{name}.evidence', height=(1.6 if item.evidence_required else 1.0) * cm,
                                       multiline=True, tooltip=item.title),
                             TextField(f'{name}.by', height=1.0 * cm, multiline=True)])
            else:
                data.append([item.code, title, str(item.get_status_display()), _multiline(_recorded(item)),
                             _multiline(_when(item))])
        story.append(KeepTogether([Paragraph(t(phase), STYLES['label']),
                                   table(data, [1.5 * cm, 6 * cm, 2.3 * cm, None, 2.6 * cm])]))
    return story


def _execution_worksheet(change):
    """
    The executor's questions: recorded answers printed, the others as fields. Questions hidden
    by the request answers are left out; a condition on another executor answer is kept as a
    note, since only the person filling in the paper knows it.
    """
    questions = list(change.template.questions.select_related('choice_list'))
    executor_codes = {q.code for q in questions if q.filled_by == QuestionFilledByChoices.EXECUTOR}
    stored = change.answers or {}
    story, section = [], None
    for q in questions:
        if q.filled_by != QuestionFilledByChoices.EXECUTOR:
            continue
        open_condition = False
        if q.condition:
            ref = referenced_code(q.condition)
            if ref in executor_codes and stored.get(ref) in answers.EMPTY:
                open_condition = True
            elif evaluate(q.condition, stored) is False:
                continue
        if q.section != section:
            section = q.section
            story.append(Paragraph(t(section), STYLES['label']))
        if stored.get(q.code) not in answers.EMPTY:
            story.append(KeepTogether([Paragraph(f'{q.code} {t(q.label)}', STYLES['label']),
                                       _multiline(answers.display(stored[q.code], q))]))
        else:
            story.append(KeepTogether(question_flowables(q, show_condition=open_condition)))
    if not story:
        return []
    return [_h2(_('Execution data')), Paragraph(t(_(
        'Answers to record while executing; already recorded ones are printed. Copy them into the online change '
        'afterwards.')), STYLES['note'])] + story


def _journal(change):
    from extras.models import JournalEntry
    entries = JournalEntry.objects.filter(assigned_object_type=ContentType.objects.get_for_model(change),
                                          assigned_object_id=change.pk).select_related('created_by').order_by('created')
    rows = [[_('Date'), _('User'), _('Entry')]]
    for j in entries:
        text = j.comments.replace('**', '')
        rows.append([timezone.localtime(j.created).strftime('%Y-%m-%d %H:%M'), str(j.created_by or '—'),
                     _multiline(text)])
    return [_h2(_('Journal')), table(rows,
                                     [3 * cm, 3.2 * cm, None])]


def build(change, mode='full', user=None):
    """PDF bytes of `change` in the layout `mode` (see MODES)."""
    from .views import answer_sections
    mode = mode if mode in MODES else 'full'
    kind = kind_label(mode)
    now = timezone.localtime()
    status = _('status when printed: %(status)s') % {'status': change.get_status_display()}
    subtitle = ' · '.join(str(p) for p in (change.template, change.get_change_type_display(), status,
                                           change.get_outcome_display() if change.outcome else '') if p)
    story = heading(kind, f'{change.number} – {change.title}', subtitle)
    story += [_h2(_('Change data')), _change_attributes(change),
              _h2(_('Request')), _answers(answer_sections(change))]
    story += _plans(change)
    story += _approvals(change)
    if mode != 'worksheet':
        story += _objects(change)
    if mode == 'full':
        if sections := answer_sections(change, QuestionFilledByChoices.EXECUTOR):
            story += [_h2(_('Execution data')), _answers(sections)]
        story += _checklist_full(change)
        if change.closure_summary:
            story += [_h2(_('Closure summary'))] + markdown(change.closure_summary)
        story += _journal(change)
    elif mode == 'worksheet':
        story += _execution_worksheet(change)
        story += _checklist_worksheet(change)
        story.append(signatures([(_('Executor'), str(change.assignee or '')), (_('Verifier'), '')]))
    else:
        approvers = ', '.join(str(a.approver) for a in change.approvals.filter(
            decision=ApprovalDecisionChoices.APPROVED).select_related('approver'))
        story.append(signatures([(_('Requester'), str(change.requester)), (_('Approver'), approvers)]))
    printed = _('Printed on %(now)s by %(user)s') % {'now': now.strftime('%Y-%m-%d %H:%M'), 'user': user or '—'}
    return document(story, f'{change.number} – {change.title}', str(kind),
                    f'{change.number} · {plain(kind)} · {printed}')
