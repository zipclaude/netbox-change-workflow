# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Building blocks of the plugin's PDF documents (request form of a template, exports of a
change): fonts, styles, fillable fields (AcroForm), question fields, tables, Markdown text
and the page layout with its footer.

Built with reportlab (platypus); the fonts are the Bitstream Vera fonts shipped with
reportlab, so no system font is needed. Choices are drawn as radio buttons or check boxes
whose outline is part of the page, so the paper copy looks the same in every viewer.
"""
import io
import os
import re
from xml.sax.saxutils import escape

import reportlab
from django.utils.translation import gettext as _
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Flowable, KeepTogether, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from .choices import LevelChoices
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


def fonts():
    if 'CW-Vera' not in pdfmetrics.getRegisteredFontNames():
        base = os.path.join(os.path.dirname(reportlab.__file__), 'fonts')
        pdfmetrics.registerFont(TTFont('CW-Vera', os.path.join(base, 'Vera.ttf')))
        pdfmetrics.registerFont(TTFont('CW-Vera-Bold', os.path.join(base, 'VeraBd.ttf')))
        pdfmetrics.registerFont(TTFont('CW-Vera-Italic', os.path.join(base, 'VeraIt.ttf')))
        pdfmetrics.registerFontFamily('CW-Vera', normal='CW-Vera', bold='CW-Vera-Bold', italic='CW-Vera-Italic',
                                      boldItalic='CW-Vera-Bold')


# registered on import: a Paragraph resolves its fonts when it is created
fonts()

FRAME_W = A4[0] - 3.6 * cm - 12  # page width less margins and frame padding


def plain(text):
    text = str(text or '')
    for k, v in _GLYPHS.items():
        text = text.replace(k, v)
    return text


def t(text):
    """Text for a Paragraph (XML markup)."""
    return escape(plain(text))


_LATIN1 = str.maketrans({'–': '-', '—': '-', '‘': "'", '’': "'", '“': '"', '”': '"', '€': 'EUR', '•': '-'})


def ascii_safe(text):
    """Field values and options are written with a standard PDF font: keep them in Latin-1."""
    return plain(text).translate(_LATIN1).encode('latin-1', 'replace').decode('latin-1')


STYLES = {
    'title': ParagraphStyle('title', fontName='CW-Vera-Bold', fontSize=15, leading=19, spaceAfter=2),
    'kind': ParagraphStyle('kind', fontName='CW-Vera-Bold', fontSize=9, leading=11, textColor=colors.HexColor('#444444')),
    'h2': ParagraphStyle('h2', fontName='CW-Vera-Bold', fontSize=11.5, leading=14, spaceBefore=10, spaceAfter=4,
                         textColor=colors.HexColor('#1f3b5c')),
    'label': ParagraphStyle('label', fontName='CW-Vera-Bold', fontSize=9, leading=11, spaceBefore=5),
    'body': ParagraphStyle('body', fontName='CW-Vera', fontSize=9, leading=11.5),
    'note': ParagraphStyle('note', fontName='CW-Vera', fontSize=7.5, leading=9.5, textColor=colors.HexColor('#555555')),
    'cell': ParagraphStyle('cell', fontName='CW-Vera', fontSize=7.5, leading=9),
    'cellb': ParagraphStyle('cellb', fontName='CW-Vera-Bold', fontSize=7.5, leading=9),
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
            name=self.name, tooltip=ascii_safe(self.tooltip or self.name), value=ascii_safe(self.value),
            x=0, y=1, width=self.width, height=self.height, relative=True,
            fontName='Helvetica', fontSize=0 if self.multiline else 9,  # 0: auto size
            borderColor=BORDER, fillColor=FILL, borderWidth=0.6, forceBorder=True,
            fieldFlags='multiline' if self.multiline else '', maxlen=None)


class ChoiceGroup(Flowable):
    """Radio buttons (one answer) or check boxes (several), with their labels, wrapped on lines."""
    BOX = 9
    GAP = 14

    def __init__(self, name, options, multiple=False, selected=(), values=None):
        super().__init__()
        self.name, self.options, self.multiple, self.selected = name, list(options), multiple, set(selected)
        # export value of each option (radio) or name suffix (check box); default o1, o2…
        self.values = list(values) if values else [f'o{i + 1}' for i in range(len(self.options))]

    def _layout(self, width):
        x, y, placed = 0, 0, []
        for i, option in enumerate(self.options):
            text_w = pdfmetrics.stringWidth(plain(option), 'CW-Vera', 8.5)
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
                      'fillColor': CLEAR, 'borderWidth': 0, 'tooltip': ascii_safe(option)}
            if self.multiple:
                self.canv.acroForm.checkbox(name=f'{self.name}.{self.values[i].lstrip("o")}',
                                            checked=option in self.selected,
                                            buttonStyle='check', fieldFlags='', **common)
            else:
                self.canv.acroForm.radio(name=self.name, value=self.values[i], selected=option in self.selected,
                                         buttonStyle='circle', shape='circle', fieldFlags='noToggleToOff radio',
                                         **common)
            self.canv.setFont('CW-Vera', 8.5)
            self.canv.drawString(x + self.BOX + 4, yy + 1.5, plain(option))


class DropDown(Flowable):
    def __init__(self, name, options, value=''):
        super().__init__()
        self.name, self.options, self.value = name, [ascii_safe(o) for o in options], ascii_safe(value)

    def wrap(self, avail_width, avail_height):
        self.width = min(avail_width, 10 * cm)
        return self.width, FIELD_H + 2

    def draw(self):
        # the blank entry is a space: reportlab (5.1) fails on a choice whose value is empty
        self.canv.acroForm.choice(
            name=self.name, tooltip=self.name, options=[' ', *self.options], value=self.value if self.value in
            self.options else ' ', x=0, y=1, width=self.width, height=FIELD_H, relative=True, fontName='Helvetica',
            fontSize=9, borderColor=BORDER, fillColor=FILL, borderWidth=0.6, forceBorder=True, fieldFlags='combo')


def question_flowables(q, prefix='q', show_condition=True):
    """Label, notes and the field(s) of one question, blank (its default, if any)."""
    name = f'{prefix}.{q.code}'
    label = f'{q.code} {t(q.label)}' + (' *' if q.required else '')
    parts = [Paragraph(label, STYLES['label'])]
    notes = []
    if q.help_text:
        notes.append(t(q.help_text))
    if q.condition and show_condition:
        notes.append(_('Only if %(condition)s') % {'condition': t(q.condition)})
    default = q.default or ''
    if q.type == Q.TABLE:
        definition = q.table or {}
        columns = [c for c in definition.get('columns', []) if isinstance(c, dict)]
        count = max(int(definition.get('min_rows') or 0), TABLE_ROWS)
        if definition.get('max_rows'):
            count = min(count, int(definition['max_rows']))
        from .answers import column_choices, table_row_labels
        labels = table_row_labels(definition, count)
        header = [''] + [Paragraph(t((c.get('label') or c['name']) + (f' ({c["suffix"]})' if c.get('suffix') else '')),
                                   STYLES['cell']) for c in columns]
        rows = [header]
        for r, row_label in enumerate(labels, start=1):
            rows.append([Paragraph(t(row_label), STYLES['cell'])] +
                        [TextField(f'{name}.{r}.{c["name"]}', height=0.55 * cm) for c in columns])
        width = (FRAME_W - 2.4 * cm) / max(len(columns), 1)
        table = Table(rows, colWidths=[2.4 * cm] + [width] * len(columns), repeatRows=1)
        table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'MIDDLE'), ('FONTSIZE', (0, 0), (-1, -1), 7.5),
                                   ('LINEBELOW', (0, 0), (-1, 0), 0.5, BORDER),
                                   ('LEFTPADDING', (0, 0), (-1, -1), 2), ('RIGHTPADDING', (0, 0), (-1, -1), 2)]))
        for c in columns:
            values = [v for v in column_choices(c) if v] if c.get('type') in ('select',) else []
            if values:
                notes.append(f'{t(c.get("label") or c["name"])}: ' + ', '.join(t(v) for v in values))
        field = table
    elif q.type in (Q.SELECT, Q.MULTISELECT, Q.URGENCY):
        options = [str(label) for _value, label in LevelChoices] if q.type == Q.URGENCY else q.get_choices()
        if len(options) <= MAX_RADIO:
            field = ChoiceGroup(name, options, multiple=q.type == Q.MULTISELECT, selected=[default] if default else ())
        else:
            field = DropDown(name, options, default)
            notes.append(_('On paper: write the chosen value (list "%(list)s").') % {
                'list': t(q.choice_list.name if q.choice_list_id else q.code)})
    elif q.type == Q.APPLICATIONS:
        notes.append(_('Names as in the applications of NetBox; for a new one also supplier, support channel and end '
                       'date, update channel, internal contact'))
        field = TextField(name, height=LONG_H, multiline=True, tooltip=q.label)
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


def labelled(label, field):
    return [Paragraph(t(label), STYLES['label']), field]


def grid(cells):
    """Side-by-side labelled fields."""
    table = Table([cells], colWidths=[FRAME_W / len(cells)] * len(cells))
    table.setStyle(TableStyle([('VALIGN', (0, 0), (-1, -1), 'TOP'), ('LEFTPADDING', (0, 0), (-1, -1), 0),
                               ('RIGHTPADDING', (0, 0), (-1, -1), 8), ('TOPPADDING', (0, 0), (-1, -1), 0)]))
    return table


def signatures(roles):
    """Table with a row to sign for each role: (role, name already known or '')."""
    table = Table([[plain(_('Role')), plain(_('Name')), plain(_('Date')), plain(_('Signature'))],
                   *[[plain(role), plain(name), '', ''] for role, name in roles]],
                  colWidths=[3.5 * cm, 5 * cm, 3 * cm, None], rowHeights=[0.6 * cm] + [1.4 * cm] * len(roles))
    table.setStyle(TableStyle([('FONTNAME', (0, 0), (-1, -1), 'CW-Vera'),
                               ('FONTNAME', (0, 0), (-1, 0), 'CW-Vera-Bold'),
                               ('FONTSIZE', (0, 0), (-1, -1), 8.5), ('GRID', (0, 0), (-1, -1), 0.5, BORDER),
                               ('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#eeeeee')),
                               ('VALIGN', (0, 0), (-1, -1), 'TOP')]))
    return KeepTogether([Paragraph(t(_('Signatures')), STYLES['h2']), table])


def table(rows, widths, header=True):
    """Bordered table of texts (strings become Paragraphs, so they wrap)."""
    data = [[c if isinstance(c, (Flowable, list)) else Paragraph(t(c), STYLES['cellb' if header and r == 0 else 'cell'])
             for c in row] for r, row in enumerate(rows)]
    total = sum(w for w in widths if w)
    free = [i for i, w in enumerate(widths) if not w]
    widths = [w or (FRAME_W - total) / len(free) for w in widths]
    result = Table(data, colWidths=widths, repeatRows=1 if header else 0)
    style = [('GRID', (0, 0), (-1, -1), 0.4, colors.HexColor('#bbbbbb')), ('VALIGN', (0, 0), (-1, -1), 'TOP'),
             ('LEFTPADDING', (0, 0), (-1, -1), 3), ('RIGHTPADDING', (0, 0), (-1, -1), 3)]
    if header:
        style.append(('BACKGROUND', (0, 0), (-1, 0), colors.HexColor('#eeeeee')))
    result.setStyle(TableStyle(style))
    return result


def attributes(pairs):
    """Two-column table: label, value."""
    return table([[label, value] for label, value in pairs], [4.2 * cm, None], header=False)


_INLINE = ((re.compile(r'\*\*(.+?)\*\*'), r'<b>\1</b>'), (re.compile(r'(?<![\w*])\*(?!\s)(.+?)\*'), r'<i>\1</i>'),
           (re.compile(r'`([^`]+)`'), r'<font name="Courier">\1</font>'))


def _inline(text):
    text = t(text)
    for pattern, repl in _INLINE:
        text = pattern.sub(repl, text)
    return text


def markdown(text, style='body'):
    """Flowables for the Markdown subset used in the texts: paragraphs, headings, lists, bold, italic, code."""
    text = (text or '').strip()
    if not text:
        return [Paragraph('—', STYLES['note'])]
    result = []
    for block in re.split(r'\n\s*\n', text):
        lines = block.splitlines()
        if all(re.match(r'\s*([-*+]|\d+[.)])\s+', line) for line in lines if line.strip()):
            for line in lines:
                if m := re.match(r'(\s*)([-*+]|\d+[.)])\s+(.*)', line):
                    indent = 12 + 10 * (len(m[1]) // 2)
                    item_style = ParagraphStyle('li', parent=STYLES[style], leftIndent=indent, bulletIndent=indent - 10)
                    result.append(Paragraph(_inline(m[3]), item_style,
                                            bulletText='-' if m[2] in '-*+' else m[2]))
        elif m := re.match(r'#{1,6}\s+(.*)', block):
            result.append(Paragraph(_inline(m[1]), STYLES['label']))
        else:
            result.append(Paragraph('<br/>'.join(_inline(line) for line in lines), STYLES[style]))
        result.append(Spacer(1, 3))
    return result


def document(story, title, subject, footer_left):
    """PDF bytes of `story` on A4, with a footer: `footer_left` and the page number."""
    fonts()
    buffer = io.BytesIO()

    def footer(canvas, doc):
        canvas.saveState()
        canvas.setFont('CW-Vera', 7)
        canvas.setFillColor(colors.HexColor('#666666'))
        canvas.drawString(doc.leftMargin, 1.0 * cm, plain(footer_left))
        canvas.drawRightString(A4[0] - doc.rightMargin, 1.0 * cm, _('Page %(page)s') % {'page': doc.page})
        canvas.restoreState()

    doc = SimpleDocTemplate(buffer, pagesize=A4, leftMargin=1.8 * cm, rightMargin=1.8 * cm, topMargin=1.6 * cm,
                            bottomMargin=1.8 * cm, title=plain(title), author='NetBox', subject=plain(subject))
    doc.build(story, onFirstPage=footer, onLaterPages=footer)
    return buffer.getvalue()


def heading(kind, title, subtitle):
    return [Paragraph(t(kind).upper(), STYLES['kind']), Paragraph(t(title), STYLES['title']),
            Paragraph(t(subtitle), STYLES['body'])]
