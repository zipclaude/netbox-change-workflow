# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Answers: form fields built from the template questions, visibility, validation,
storage format, title generation and automatic N/A of checklist items.

Questions are answered by the requester (the request, until approval) or by the executor
(the execution data, while executing). Both are stored together, so conditions and
"N/A when" can refer to any earlier question.

Stored format (Change.answers): {code: value} for the visible questions only, where
value is a string, an integer, an ISO date, a list of strings (multiple selection) or
{"id": pk, "display": "..."} for NetBox objects (the display text keeps the answer
readable after the object is renamed or deleted).
"""
import datetime
import re

from django import forms
from django.apps import apps
from django.core.exceptions import ValidationError
from django.utils.html import format_html, format_html_join, mark_safe
from django.utils.translation import gettext as _

from utilities.forms.fields import DynamicModelChoiceField
from utilities.forms.widgets import DatePicker

from . import secret_filter
from .choices import ChecklistItemStatusChoices as I
from .choices import ImpactChoices, LevelChoices, QuestionTargetChoices
from .choices import QuestionFilledByChoices as F
from .choices import QuestionTypeChoices as Q
from .conditions import evaluate, referenced_code

FIELD_PREFIX = 'q_'
EMPTY = (None, '', [], ())


def field_name(question):
    return f'{FIELD_PREFIX}{question.code}'


# Secondary line of the NetBox selector options (key of the brief API representation).
# Tenants: the slug starts with the customer code space and code ("dc-31-…"), which the name lacks.
TENANT_CONTEXT = {'description': 'slug'}
SELECTOR_CONTEXT = {('tenancy', 'tenant'): TENANT_CONTEXT}


def object_model(question):
    app_label, model = Q.OBJECT_TYPES[question.type]
    return apps.get_model(app_label, model)


def controlling_codes(questions):
    """Codes referenced by some condition: changing them must re-render the form."""
    return {referenced_code(q.condition) for q in questions if q.condition} - {None}


def visible(questions, raw, filled_by=None):
    """
    Questions shown for the raw answers (conditions only see earlier visible questions),
    optionally only those answered by `filled_by`. `questions` must be all the questions
    of the template, in order, when the conditions may refer to the other side's answers.
    """
    shown, seen = [], {}
    for q in questions:
        if not q.condition or evaluate(q.condition, seen):
            shown.append(q)
            seen[q.code] = raw.get(q.code)
    return [q for q in shown if filled_by is None or q.filled_by == filled_by]


def other_answers(template, stored, filled_by):
    """Stored answers to the questions of the other side (kept when one side saves)."""
    codes = set(template.questions.exclude(filled_by=filled_by).values_list('code', flat=True))
    return {code: value for code, value in (stored or {}).items() if code in codes}


def missing_execution_data(change):
    """Required executor questions, visible for the current answers, still without an answer."""
    questions = list(change.template.questions.all())
    return [q for q in visible(questions, change.answers or {}, F.EXECUTOR)
            if q.required and change.answers.get(q.code) in EMPTY]


# ---------------------------------------------------------------- table questions (repeated rows)

TABLE_COLUMN_TYPES = ('text', 'integer', 'select')
_ROW_KEY = re.compile(r'^(?P<name>.+)-(?P<row>\d+)-(?P<col>\w+)$')


def table_definition_errors(definition):
    """Problems of a table definition (empty list when valid)."""
    from .models import ChoiceList
    errors = []
    columns = definition.get('columns') if isinstance(definition, dict) else None
    if not columns or not isinstance(columns, list):
        return [_('A table needs a list of "columns".')]
    names = [c.get('name') for c in columns if isinstance(c, dict)]
    if len(names) != len(columns) or not all(names) or len(set(names)) != len(names):
        errors.append(_('Every column needs a unique "name".'))
    for c in columns:
        if not isinstance(c, dict):
            continue
        if c.get('type', 'text') not in TABLE_COLUMN_TYPES:
            errors.append(_('Column {name}: type must be text, integer or select.').format(name=c.get('name')))
        if c.get('type') == 'select' and not (c.get('choices') or c.get('list')):
            errors.append(_('Column {name}: a select needs "choices" or "list".').format(name=c.get('name')))
        if c.get('list') and not ChoiceList.objects.filter(name=c['list']).exists():
            errors.append(_('Column {name}: unknown list {list}.').format(name=c.get('name'), list=c['list']))
        if c.get('pattern'):
            try:
                re.compile(c['pattern'])
            except re.error:
                errors.append(_('Column {name}: invalid pattern.').format(name=c.get('name')))
    return errors


def table_row_labels(definition, count):
    first = definition.get('first_row') or ''
    label = definition.get('row_label') or ''
    return [first if (i == 0 and first) else f'{label} {i + 1}'.strip() for i in range(count)]


def column_choices(column, current=()):
    from .models import ChoiceList
    if column.get('list'):
        lst = ChoiceList.objects.filter(name=column['list']).first()
        values = lst.values() if lst else []
    else:
        values = list(column.get('choices') or [])
    for v in current:  # values kept by existing answers
        if v and v not in values:
            values.append(v)
    return values


def rows_from(data, name):
    """Rows posted as "<name>-<row>-<column>" (form data or the query string of a re-render)."""
    rows = {}
    for key in data:
        m = _ROW_KEY.match(key)
        if m and m['name'] == name:
            value = data.get(key)
            rows.setdefault(int(m['row']), {})[m['col']] = '' if value is None else str(value)
    return [rows[i] for i in sorted(rows)]


def _blank(row):
    return not any(str(v).strip() for v in (row or {}).values() if v is not None)


class TableWidget(forms.Widget):
    """A table of inputs, one row per entry, always with one empty row at the end."""

    def __init__(self, definition, current=(), attrs=None):
        super().__init__(attrs)
        self.definition = definition
        self.current = current

    def value_from_datadict(self, data, files, name):
        return rows_from(data, name)

    def value_omitted_from_data(self, data, files, name):
        return not any(_ROW_KEY.match(k) and _ROW_KEY.match(k)['name'] == name for k in data)

    def render(self, name, value, attrs=None, renderer=None):
        columns = self.definition['columns']
        rows = [dict(r) for r in (value or []) if isinstance(r, dict)]
        min_rows = max(int(self.definition.get('min_rows') or 1), 1)
        while len(rows) < min_rows:
            rows.append({})
        # one empty row after the mandatory ones and after the last filled row
        if (len(rows) == min_rows or not _blank(rows[-1])) and len(rows) < int(self.definition.get('max_rows') or 50):
            rows.append({})
        labels = table_row_labels(self.definition, len(rows))
        head = format_html_join('', '<th class="small">{}{}</th>', (
            (c.get('label') or c['name'], ' *' if c.get('required') else '') for c in columns))
        body = []
        for i, row in enumerate(rows):
            cells = []
            for c in columns:
                field = f'{name}-{i}-{c["name"]}'
                current = '' if row.get(c['name']) is None else str(row.get(c['name']))
                if c.get('type') == 'select':
                    options = format_html_join('', '<option value="{}"{}>{}</option>', (
                        (v, mark_safe(' selected') if v == current else '', v)
                        for v in ['', *column_choices(c, [current])]))
                    cells.append(format_html('<td><select name="{}" class="form-select form-select-sm">{}</select></td>',
                                             field, options))
                else:
                    kind = 'number' if c.get('type') == 'integer' else 'text'
                    cells.append(format_html(
                        '<td><input type="{}" name="{}" value="{}" class="form-control form-control-sm"{}></td>',
                        kind, field, current, mark_safe(' min="1"') if kind == 'number' else ''))
            body.append(format_html('<tr><th class="small text-nowrap">{}</th>{}</tr>', labels[i],
                                    mark_safe(''.join(cells))))
        return format_html(
            '<table class="table table-sm mb-1"><thead><tr><th></th>{}</tr></thead><tbody>{}</tbody></table>'
            '<button type="button" class="btn btn-sm btn-outline-primary" hx-get="." hx-include="#form_fields" '
            'hx-target="#form_fields"><i class="mdi mdi-plus"></i> {}</button>',
            head, mark_safe(''.join(body)), _('Add row'))


class TableField(forms.Field):
    def __init__(self, definition, current=(), **kwargs):
        self.definition = definition
        super().__init__(widget=TableWidget(definition, current), **kwargs)

    def clean(self, value):
        columns = self.definition['columns']
        rows, errors = [], []
        source = [r for r in (value or []) if isinstance(r, dict)]
        labels = table_row_labels(self.definition, len(source))
        for i, raw in enumerate(source):
            if _blank(raw):
                continue
            label = labels[i]
            row = {}
            for c in columns:
                v = raw.get(c['name'])
                v = '' if v is None else str(v).strip()
                name = c.get('label') or c['name']
                if not v:
                    if c.get('required'):
                        errors.append(_('{row}: "{column}" is required.').format(row=label, column=name))
                    continue
                if c.get('type') == 'integer':
                    if not v.isdigit() or int(v) < 1:
                        errors.append(_('{row}: "{column}" must be a positive number.').format(row=label, column=name))
                        continue
                    v = int(v)
                elif c.get('type') == 'select' and v not in column_choices(c, [
                        r.get(c['name']) for r in (self.widget.current or []) if isinstance(r, dict)]):
                    errors.append(_('{row}: "{value}" is not a valid choice for "{column}".').format(
                        row=label, value=v, column=name))
                    continue
                elif c.get('pattern') and not re.fullmatch(c['pattern'], v):
                    errors.append(f'{label}: {c.get("pattern_message") or name}')
                    continue
                if isinstance(v, str) and secret_filter.looks_like_secret(v):
                    errors.append(_('{row}: "{column}" looks like a credential.').format(row=label, column=name))
                    continue
                row[c['name']] = v
            rows.append(row)
        if errors:
            raise ValidationError(errors)
        if self.required and len(rows) < max(int(self.definition.get('min_rows') or 1), 1):
            raise ValidationError(_('Fill in at least the first row ({label}).').format(
                label=table_row_labels(self.definition, 1)[0]))
        return rows


# ---------------------------------------------------------------- form fields

def build_field(question, current=None):
    common = {'label': question.label, 'required': question.required, 'help_text': question.help_text}
    t = question.type
    if t == Q.TEXT:
        return forms.CharField(max_length=500, **common)
    if t == Q.LONGTEXT:
        return forms.CharField(widget=forms.Textarea(attrs={'rows': 3}), **common)
    if t == Q.INTEGER:
        return forms.IntegerField(min_value=0, **common)
    if t == Q.DATE:
        return forms.DateField(widget=DatePicker(), **common)
    if t == Q.URGENCY:
        return forms.ChoiceField(choices=LevelChoices, **common)
    if t in Q.CHOICE_TYPES:
        values = question.get_choices()
        for v in (current if isinstance(current, list) else [current]):
            if v not in EMPTY and v not in values:  # an inactive value kept by an existing answer
                values.append(v)
        if t == Q.MULTISELECT:
            return forms.MultipleChoiceField(choices=[(v, v) for v in values], **common)
        return forms.ChoiceField(choices=[('', '---------')] + [(v, v) for v in values], **common)
    if t in Q.OBJECT_TYPES:
        model = object_model(question)
        return DynamicModelChoiceField(queryset=model.objects.all(),
                                       context=SELECTOR_CONTEXT.get((model._meta.app_label, model._meta.model_name)),
                                       **common)
    if t == Q.TABLE:
        return TableField(question.table, current=current if isinstance(current, list) else (), **common)
    raise ValueError(f'Unknown question type {t}')


def initial_value(question, stored):
    if stored in EMPTY:
        return question.default or None
    if isinstance(stored, dict):
        return stored.get('id')
    return stored


def table_lines(question, rows):
    """One line per row: "Sistema: SSD · 80 GB · C: · ..." """
    columns = (question.table or {}).get('columns', []) if question else []
    labels = table_row_labels(question.table or {}, len(rows)) if question else [''] * len(rows)
    lines = []
    for label, row in zip(labels, rows):
        if columns:
            parts = [f'{row[c["name"]]} {c.get("suffix", "")}'.strip() for c in columns if row.get(c['name'])
                     not in (None, '')]
        else:
            parts = [str(v) for v in row.values() if v not in (None, '')]
        lines.append(f'{label}: ' + ' · '.join(parts) if label else ' · '.join(parts))
    return lines


def serialize(question, value):
    if value in EMPTY:
        return None
    if question.type in Q.OBJECT_TYPES:
        return {'id': value.pk, 'display': str(value)}
    if isinstance(value, datetime.date):
        return value.isoformat()
    if isinstance(value, str):
        return value.strip() or None
    return value


# ---------------------------------------------------------------- API validation

def validate(template, data, stored=None, filled_by=F.REQUESTER):
    """
    Validate raw answers (API) to the questions of `filled_by` against the template; return the
    stored format, keeping the stored answers of the other side. `stored` are the answers
    already saved: only those may keep an inactive list value.
    """
    stored = stored or {}
    if not isinstance(data, dict):
        raise ValidationError(_('Answers must be an object {code: value}.'))
    questions = list(template.questions.select_related('choice_list'))
    known = {q.code for q in questions}
    errors = {code: _('Unknown question.') for code in data if code not in known}
    kept = other_answers(template, stored, filled_by)
    own = {q.code for q in questions if q.filled_by == filled_by}
    for code in data:
        if code in known and code not in own:
            errors[code] = _('This question is answered by the executor.') if filled_by == F.REQUESTER else \
                _('This question is answered by the requester.')
    answers = {}
    raw = {**{k: v for k, v in stored.items() if k in kept}, **data} if filled_by == F.EXECUTOR else data
    for q in visible(questions, raw, filled_by):
        raw = data.get(q.code)
        if q.type == Q.TABLE and raw is not None and not isinstance(raw, list):
            errors[q.code] = _('A table answer must be a list of rows.')
            continue
        if isinstance(raw, dict):
            raw = raw.get('id')
        field = build_field(q, stored.get(q.code))
        if isinstance(field, DynamicModelChoiceField):
            field = forms.ModelChoiceField(queryset=field.queryset, required=q.required)
        try:
            empty = [] if q.type in (Q.MULTISELECT, Q.TABLE) else ''
            value = field.clean(raw if raw is not None else empty)
            result = serialize(q, value)
            if isinstance(result, str):
                secret_filter.check(result)
        except ValidationError as exc:
            errors[q.code] = ' '.join(exc.messages)
            continue
        if result is not None:
            answers[q.code] = result
    if errors:
        raise ValidationError(errors)
    return {**kept, **answers}


# ---------------------------------------------------------------- effects on the change

def display(value, question=None):
    if isinstance(value, list) and value and all(isinstance(r, dict) and 'display' not in r for r in value):
        return '\n'.join(table_lines(question, value))
    if isinstance(value, dict):
        return str(value.get('display', ''))
    if isinstance(value, list):
        return ', '.join(map(str, value))
    return '' if value is None else str(value)


_PLACEHOLDER = re.compile(r'\{(?P<code>[A-Za-z][\w.]*)(?P<short>\|short)?\}')


def render_title(template, answers):
    def repl(m):
        text = display(answers.get(m['code']))
        return text.split(' – ')[0] if m['short'] else text
    title = _PLACEHOLDER.sub(repl, template.title_template)
    title = re.sub(r'\(\s*\)', '', title)
    title = re.sub(r'(\s*–\s*)+–', ' –', title)
    title = re.sub(r'\s+', ' ', title).strip(' –')
    return title[:200]


def apply_targets(change, answers):
    """Copy answers into the change fields named by the questions' targets."""
    for q in change.template.questions.filter(target__in=QuestionTargetChoices.CHANGE_FIELDS):
        value = answers.get(q.code)
        if q.target == QuestionTargetChoices.TENANT:
            change.tenant_id = value.get('id') if isinstance(value, dict) else None
        elif q.target == QuestionTargetChoices.TICKET:
            change.ticket = str(value or '')[:50]
        elif q.target == QuestionTargetChoices.URGENCY and value in LevelChoices.values():
            change.urgency = value
        elif q.target == QuestionTargetChoices.IMPACT and value in ImpactChoices.values():
            change.impact = value


def apply_auto_na(change):
    """Set (or undo) "not applicable" on checklist items whose condition depends on the answers."""
    from .models import ChecklistItem
    for item in change.checklist.exclude(na_when=''):
        result = evaluate(item.na_when, change.answers)
        if result is True and item.status == I.TODO:
            ChecklistItem.objects.filter(pk=item.pk).update(
                status=I.NOT_APPLICABLE, auto_na=True, done_by=None, done_at=None,
                na_reason=_('From the request ({condition})').format(condition=item.na_when)[:200],
            )
        elif result is False and item.auto_na:
            ChecklistItem.objects.filter(pk=item.pk).update(status=I.TODO, auto_na=False, na_reason='')
