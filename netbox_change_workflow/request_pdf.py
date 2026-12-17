# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Blank request form of a change template as a fillable PDF (AcroForm), to fill in on screen
or by hand on paper. One field per requester question, named "q.<code>" (table cells
"q.<code>.<row>.<column>", multiple choices "q.<code>.<n>"), plus the change fields
("change.<name>"): the names are stable, so a filled form can be read back by a script.
"""
from django.utils import timezone
from django.utils.translation import gettext as _
from reportlab.platypus import KeepTogether, Paragraph

from .choices import ImpactChoices, LevelChoices, QuestionFilledByChoices, QuestionTargetChoices
from .pdf_base import (
    LONG_H,
    STYLES,
    ChoiceGroup,
    TextField,
    document,
    grid,
    heading,
    labelled,
    question_flowables,
    signatures,
    t,
)


def build(template, user=None):
    """PDF bytes of the blank request form of `template`."""
    story = heading(_('Change request form'), template.name, template.get_change_type_display() +
                    (f' · {template.description}' if template.description else ''))
    story.append(Paragraph(_('Fill in on screen or print and fill in by hand. Required answers are marked with *. '
                             'The request is then entered in NetBox, where the answers are checked.'), STYLES['note']))

    questions = list(template.questions.filter(filled_by=QuestionFilledByChoices.REQUESTER))
    targets = {q.target for q in questions if q.target}

    story.append(Paragraph(t(_('Change data')), STYLES['h2']))
    if not template.title_template:
        story += labelled(_('Title'), TextField('change.title'))
    row = []
    if QuestionTargetChoices.TICKET not in targets:
        row.append(labelled(_('Ticket'), TextField('change.ticket')))
    row.append(labelled(_('Requester'), TextField('change.requester',
                                                  user.get_full_name() or user.username if user else '')))
    row.append(labelled(_('Date'), TextField('change.date')))
    story.append(grid(row))
    levels = []
    if QuestionTargetChoices.URGENCY not in targets:
        levels.append(labelled(_('Urgency'), ChoiceGroup('change.urgency', [str(lb) for _v, lb in LevelChoices])))
    if QuestionTargetChoices.IMPACT not in targets:
        levels.append(labelled(_('Impact'), ChoiceGroup('change.impact', [str(lb) for _v, lb in ImpactChoices])))
    if levels:
        story.append(grid(levels))
    story.append(grid([labelled(_('Planned start'), TextField('change.planned_start')),
                       labelled(_('Planned end'), TextField('change.planned_end'))]))

    section = None
    for q in questions:
        if q.section != section:
            section = q.section
            story.append(Paragraph(t(section), STYLES['h2']))
        story.append(KeepTogether(question_flowables(q)))

    story.append(Paragraph(t(_('Plans')), STYLES['h2']))
    for name, label, default in (('description', _('Description'), ''),
                                 ('impact_analysis', _('Impact analysis'), template.default_impact_analysis),
                                 ('implementation_plan', _('Implementation plan'), template.default_implementation_plan),
                                 ('rollback_plan', _('Rollback plan'), template.default_rollback_plan)):
        story.append(KeepTogether(labelled(label, TextField(f'change.{name}', default, height=LONG_H,
                                                            multiline=True, tooltip=label))))
    story.append(signatures([(_('Requester'), ''), (_('Approver'), '')]))
    now = timezone.localtime()
    return document(story, f'{template.name} – {_("Change request")}', template.name,
                    f'{template.name} · ' + _('Form generated on %(date)s') % {'date': now.strftime('%Y-%m-%d')})
