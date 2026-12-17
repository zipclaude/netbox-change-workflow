# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Blank request form of a change template as a fillable PDF (AcroForm), to fill in on screen
or by hand on paper. One field per requester question, named "q.<code>" (table cells
"q.<code>.<row>.<column>", multiple choices "q.<code>.<n>"), plus the change fields
("change.<name>"): the names are stable, so a filled form can be read back by a script.

Choices are drawn as radio buttons or check boxes, visible on paper too; long lists become
a drop-down with a note. Built with reportlab (platypus); the fonts are the Bitstream Vera
fonts shipped with reportlab, so no system font is needed.
"""
import io
import os
from xml.sax.saxutils import escape

import reportlab
from django.utils import timezone
from django.utils.translation import gettext as _
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .choices import ImpactChoices, LevelChoices, QuestionFilledByChoices, QuestionTargetChoices
from .choices import QuestionTypeChoices as Q

MAX_RADIO = 15          # longer lists become a drop-down
TABLE_ROWS = 3          # rows of a table question without min_rows
FIELD_H = 0.6 * cm
LONG_H = 2.4 * cm
BORDER = colors.HexColor('#777777')
FILL = colors.HexColor('#f4f7fb')
CLEAR = colors.Color(1, 1, 1, alpha=0)
# Vera lacks a few symbols used in conditions and texts
_GLYPHS = {'≠': '!=', '→': '->', '≥': '>=', '≤': '<=', '…': '...'}


def _fonts():
    if 'CW-Vera' not in pdfmetrics.getRegisteredFontNames():
        base = os.path.join(os.path.dirname(reportlab.__file__), 'fonts')
        pdfmetrics.registerFont(TTFont('CW-Vera', os.path.join(base, 'Vera.ttf')))
        pdfmetrics.registerFont(TTFont('CW-Vera-Bold', os.path.join(base, 'VeraBd.ttf')))
        pdfmetrics.registerFont(TTFont('CW-Vera-Italic', os.path.join(base, 'VeraIt.ttf')))
        pdfmetrics.registerFontFamily('CW-Vera', normal='CW-Vera', bold='CW-Vera-Bold', italic='CW-Vera-Italic',
                                      boldItalic='CW-Vera-Bold')


FRAME_W = A4[0] - 3.6 * cm - 12  # page width less margins and frame padding


def _plain(text):
    text = str(text or '')
    for k, v in _GLYPHS.items():
        text = text.replace(k, v)
    return text


def _t(text):
    """Text for a Paragraph (XML markup)."""
    return escape(_plain(text))


_LATIN1 = str.maketrans({'–': '-', '—': '-', '‘': "'", '’': "'", '“': '"', '”': '"', '€': 'EUR', '•': '-'})


def _ascii_safe(text):
    """Field values and options are written with a standard PDF font: keep them in Latin-1."""
    return _plain(text).translate(_LATIN1).encode('latin-1', 'replace').decode('latin-1')


STYLES = {
    'title': ParagraphStyle('title', fontName='CW-Vera-Bold', fontSize=15, leading=19, spaceAfter=2),
    'kind': ParagraphStyle('kind', fontName='CW-Vera-Bold', fontSize=9, leading=11, textColor=colors.HexColor('#444444')),
    'h2': ParagraphStyle('h2', fontName='CW-Vera-Bold', fontSize=11.5, leading=14, spaceBefore=10, spaceAfter=4,
                         textColor=colors.HexColor('#1f3b5c')),
    'label': ParagraphStyle('label', fontName='CW-Vera-Bold', fontSize=9, leading=11, spaceBefore=5),
    'body': ParagraphStyle('body', fontName='CW-Vera', fontSize=9, leading=11.5),
    'note': ParagraphStyle('note', fontName='CW-Vera', fontSize=7.5, leading=9.5, textColor=colors.HexColor('#555555')),
    'cell': ParagraphStyle('cell', fontName='CW-Vera', fontSize=7.5, leading=9),
}


class TextField(Flowable):
    def __init__(self, name, value='', height=FIELD_H, width=None, multiline=False, tooltip=''):
        super().__init__()
        self.name, self.value, self.multiline, self.tooltip = name, value, multiline, tooltip
        self.height, self.fixed_width = height, width

    def wrap(self, avail_width, avail_height):
        self.width = self.fixed_width or avail_width
        return self.width, self.height + 2

    def draw(self):
        self.canv.acroForm.textfield(
            name=self.name, tooltip=_ascii_safe(self.tooltip or self.name), value=_ascii_safe(self.value),
            x=0, y=1, width=self.width, height=self.height, relative=True,
            fontName='Helvetica', fontSize=0 if self.multiline else 9,  # 0: auto size
            borderColor=BORDER, fillColor=FILL, borderWidth=0.6, forceBorder=True,
            fieldFlags='multiline' if self.multiline else '', maxlen=None)


class ChoiceGroup(Flowable):
    """Radio buttons (one answer) or check boxes (several), with their labels, wrapped on lines."""
    BOX = 9
    GAP = 14

    def __init__(self, name, options, multiple=False, selected=()):
        super().__init__()
        self.name, self.options, self.multiple, self.selected = name, list(options), multiple, set(selected)

    def _layout(self, width):
        x, y, placed = 0, 0, []
        for i, option in enumerate(self.options):
            text_w = pdfmetrics.stringWidth(_plain(option), 'CW-Vera', 8.5)
            w = self.BOX + 4 + text_w + self.GAP
            if x and x + w > width:
                x, y = 0, y + self.BOX + 6
            placed.append((i, option, x, y))
            x += w
        return placed, y + self.BOX + 4

    def wrap(self, avail_width, avail_height):
        self.width = avail_width
        self.placed, self.height = self._layout(avail_width)
        return self.width, self.height

    def draw(self):
        top = self.height - self.BOX - 2
        for i, option, x, y in self.placed:
            yy = top - y
            # the printed outline is drawn on the page, the field on top has none: viewers draw
            # field borders unevenly, and the paper copy must look the same everywhere
            self.canv.setStrokeColor(BORDER)
            self.canv.setLineWidth(0.6)
            if self.multiple:
                self.canv.rect(x, yy, self.BOX, self.BOX, stroke=1, fill=0)
            else:
                self.canv.circle(x + self.BOX / 2, yy + self.BOX / 2, self.BOX / 2, stroke=1, fill=0)
            common = {'x': x, 'y': yy, 'size': self.BOX, 'relative': True, 'borderColor': CLEAR,
                      'fillColor': CLEAR, 'borderWidth': 0, 'tooltip': _ascii_safe(option)}
            if self.multiple:
                self.canv.acroForm.checkbox(name=f'{self.name}.{i + 1}', checked=option in self.selected,
                                            buttonStyle='check', fieldFlags='', **common)
            else:
                self.canv.acroForm.radio(name=self.name, value=f'o{i + 1}', selected=option in self.selected,
                                         buttonStyle='circle', shape='circle', fieldFlags='noToggleToOff radio',
                                         **common)
            self.canv.setFont('CW-Vera', 8.5)
            self.canv.drawString(x + self.BOX + 4, yy + 1.5, _plain(option))


class DropDown(Flowable):
    def __init__(self, name, options, value=''):
        super().__init__()
        self.name, self.options, self.value = name, [_ascii_safe(o) for o in options], _ascii_safe(value)

    def wrap(self, avail_width, avail_height):
        self.width = min(avail_width, 10 * cm)
        return self.width, FIELD_H + 2

    def draw(self):
        # the blank entry is a space: reportlab (5.1) fails on a choice whose value is empty
        self.canv.acroForm.choice(
            name=self.name, tooltip=self.name, options=[' ', *self.options], value=self.value if self.value in
            self.options else ' ', x=0, y=1, width=self.width, height=FIELD_H, relative=True, fontName='Helvetica',
            fontSize=9, borderColor=BORDER, fillColor=FILL, borderWidth=0.6, forceBorder=True, fieldFlags='combo')


def _question_flowables(q):
    """Label, notes and the field(s) of one requester question."""
    name = f'q.{q.code}'
    label = f'{q.code} {_t(q.label)}' + (' *' if q.required else '')
    parts = [Paragraph(label, STYLES['label'])]
    notes = []
    if q.help_text:
        notes.append(_t(q.help_text))
    if q.condition:
        notes.append(_('Only if %(condition)s') % {'condition': _t(q.condition)})
    default = q.default or ''
    if q.type == Q.TABLE:
        definition = q.table or {}
        columns = [c for c in definition.get('columns', []) if isinstance(c, dict)]
        count = max(int(definition.get('min_rows') or 0), TABLE_ROWS)
        if definition.get('max_rows'):
            count = min(count, int(definition['max_rows']))
        from .answers import column_choices, table_row_labels
        labels = table_row_labels(definition, count)
        header = [''] + [Paragraph(_t((c.get('label') or c['name']) + (f' ({c["suffix"]})' if c.get('suffix') else '')),
                                   STYLES['cell']) for c in columns]
        rows = [header]
        for r, row_label in enumerate(labels, start=1):
            rows.append([Paragraph(_t(row_label), STYLES['cell'])] +
                        [TextField(f'{name}.{r}.{c["name"]}', height=0.55 * cm) for c in columns])
        width = (FRAME_W - 2.4 * cm) / max(len(columns), 1)
        table = Table(rows, colWidths=[2.4 * cm] + [width] * len(columns), repeatRows=1)
        table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('FONTSIZE', (0, 0), (-1, -1), 7.5),
                                   ('LINEBELOW', (0, 0), (-1, 0), 0.5, BORDER),
                                   ('LEFTPADDING', (0, 0), (-1, -1), 2), ('RIGHTPADDING', (0, 0), (-1, -1), 2)]))
        for c in columns:
            values = [v for v in column_choices(c) if v] if c.get('type') in ('select',) else []
            if values:
                notes.append(f'{_t(c.get("label") or c["name"])}: ' + ', '.join(_t(v) for v in values))
        field = table
    elif q.type in (Q.SELECT, Q.MULTISELECT, Q.URGENCY):
        options = [str(label) for _value, label in LevelChoices] if q.type == Q.URGENCY else q.get_choices()
        if len(options) <= MAX_RADIO:
            field = ChoiceGroup(name, options, multiple=q.type == Q.MULTISELECT, selected=[default] if default else ())
        else:
            field = DropDown(name, options, default)
            notes.append(_('On paper: write the chosen value (list "%(list)s").') % {
                'list': _t(q.choice_list.name if q.choice_list_id else q.code)})
    elif q.type == Q.LONGTEXT:
        field = TextField(name, default, height=LONG_H, multiline=True, tooltip=q.label)
    else:
        if q.type in Q.OBJECT_TYPES or q.type == Q.VIRTUAL_MACHINE:
            notes.append(_('Name as in NetBox'))
        elif q.type == Q.DATE:
            notes.append(_('Date (YYYY-MM-DD)'))
        field = TextField(name, default, tooltip=q.label)
    if notes:
        parts.append(Paragraph(' · '.join(notes), STYLES['note']))
    parts.append(Spacer(1, 2))
    parts.append(field)
    return parts


def _labelled(label, field):
    return [Paragraph(_t(label), STYLES['label']), field]


def build(template, user=None):
    """PDF bytes of the blank request form of `template`."""
    _fonts()
    buffer = io.BytesIO()
    now = timezone.localtime()
    title = f'{template.name} – {_("Change request")}'

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('CW-Vera', 7)
        canvas.setFillColor(colors.HexColor('#666666'))
        canvas.drawString(doc.leftMargin, 1.0 * cm, _plain(template.name) + ' · ' +
                          _('Form generated on %(date)s') % {'date': now.strftime('%Y-%m-%d')})
        canvas.drawRightString(A4[0] - doc.rightMargin, 1.0 * cm, _('Page %(page)s') % {'page': doc.page})
        canvas.restoreState()

    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=1.6 * cm,
                            bottomMargin=1.8 * cm, title=title, author='NetBox', subject=template.name)
    story = [Paragraph(_t(_('Change request form')).upper(), STYLES['kind']),
             Paragraph(_t(template.name), STYLES['title']),
             Paragraph(_t(template.get_change_type_display()) +
                       (f' · {_t(template.description)}' if template.description else ''), STYLES['body']),
             Paragraph(_('Fill in on screen or print and fill in by hand. Required answers are marked with *. '
                         'The request is then entered in NetBox, where the answers are checked.'), STYLES['note'])]

    questions = list(template.questions.filter(filled_by=QuestionFilledByChoices.REQUESTER))
    targets = {q.target for q in questions if q.target}

    story.append(Paragraph(_t(_('Change data')), STYLES['h2']))
    if not template.title_template:
        story += _labelled(_('Title'), TextField('change.title'))
    row = []
    if QuestionTargetChoices.TICKET not in targets:
        row.append(_labelled(_('Ticket'), TextField('change.ticket')))
    row.append(_labelled(_('Requester'), TextField('change.requester',
                                                   user.get_full_name() or user.username if user else '')))
    row.append(_labelled(_('Date'), TextField('change.date')))
    story.append(_grid(row))
    levels = []
    if QuestionTargetChoices.URGENCY not in targets:
        levels.append(_labelled(_('Urgency'), ChoiceGroup('change.urgency', [str(lb) for _v, lb in LevelChoices])))
    if QuestionTargetChoices.IMPACT not in targets:
        levels.append(_labelled(_('Impact'), ChoiceGroup('change.impact', [str(lb) for _v, lb in ImpactChoices])))
    if levels:
        story.append(_grid(levels))
    story.append(_grid([_labelled(_('Planned start'), TextField('change.planned_start')),
                        _labelled(_('Planned end'), TextField('change.planned_end'))]))

    section = None
    for q in questions:
        if q.section != section:
            section = q.section
            story.append(Paragraph(_t(section), STYLES['h2']))
        story.append(KeepTogether(_question_flowables(q)))

    story.append(Paragraph(_t(_('Plans')), STYLES['h2']))
    for name, label, default in (('description', _('Description'), ''),
                                 ('impact_analysis', _('Impact analysis'), template.default_impact_analysis),
                                 ('implementation_plan', _('Implementation plan'), template.default_implementation_plan),
                                 ('rollback_plan', _('Rollback plan'), template.default_rollback_plan)):
        story.append(KeepTogether(_labelled(label, TextField(f'change.{name}', default, height=LONG_H,
                                                             multiline=True, tooltip=label))))

    story.append(Paragraph(_t(_('Signatures')), STYLES['h2']))
    sign = Table([[_plain(_('Role')), _plain(_('Name')), _plain(_('Date')), _plain(_('Signature'))],
                  [_plain(_('Requester')), '', '', ''], [_plain(_('Approver')), '', '', '']],
                 colWidths=[3.5 * cm, 5 * cm, 3 * cm, None], rowHeights=[0.6 * cm, 1.4 * cm, 1.4 * cm])
    sign.setStyle(TableStyle([('FONTNAME', (0, 0), (-1, -1), 'CW-Vera'), ('FONTNAME', (0, 0), (-1, 0), 'CW-Vera-Bold'),
                              ('FONTSIZE', (0, 0), (-1, -1), 8.5), ('GRID', (0, 0), (-1, -1), 0.5, BORDER),
                              ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#eeeeee')),
                              ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    story.append(KeepTogether([sign]))

    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


def _grid(cells):
    """Side-by-side labelled fields."""
    table = Table([cells], colWidths=[FRAME_W / len(cells)] * len(cells))
    table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                               ('RIGHTPADDING', (0, 0), (-1, -1), 8), ('TOPPADDING', (0, 0), (-1, -1), 0)]))
    return table
