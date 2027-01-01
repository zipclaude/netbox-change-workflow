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
{"id": pk, "display": "..."} for NetBox objects (for applications a list, see applications.py; the display text keeps the answer
readable after the object is renamed or deleted). A virtual machine also keeps
"resources": its vCPUs, memory and disks when the answer was saved, so the approver
sees what the request starts from.
"""
import datetime
import re

from django import forms
from django.apps import apps
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils.html import format_html, format_html_join, mark_safe
from django.utils.translation import gettext as _

from utilities.forms.fields import DynamicModelChoiceField
from utilities.forms.widgets import DatePicker

from . import applications, secret_filter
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


def object_id(value):
    """Primary key of an object answer: stored {"id": ...}, a form value or None."""
    if isinstance(value, dict):
        value = value.get('id')
    if isinstance(value, (list, tuple)):
        value = value[0] if value else None
    try:
        return int(value) if value not in EMPTY else None
    except (TypeError, ValueError):
        return None


def tenant_code(question):
    """Code of the tenant question an applications question refers to ("tenant_id=A2"), or None."""
    from .models import parse_object_filter
    return dict(parse_object_filter(question.object_filter) or []).get('tenant_id') if question.object_filter else None


def controlling_codes(questions):
    """
    Codes whose answer changes the form, which must then re-render: those referenced by a
    condition, virtual machines (their resources are shown), the sources of disk columns and the
    tenant the applications are offered for.
    """
    codes = {referenced_code(q.condition) for q in questions if q.condition}
    codes |= {q.code for q in questions if q.type == Q.VIRTUAL_MACHINE}
    for q in questions:
        if q.type == Q.TABLE:
            codes |= {c.get('source') for c in (q.table or {}).get('columns', []) if isinstance(c, dict)}
        if q.type == Q.APPLICATIONS:
            codes.add(tenant_code(q))
    return codes - {None}


# ---------------------------------------------------------------- virtual machine resources

def _number(value):
    """A Decimal (vCPUs) as an int when integral, else a float: JSON friendly."""
    if value is None:
        return None
    return int(value) if value == int(value) else float(value)


def vm_resources(vm):
    """vCPUs, memory (MB) and disks [{name, size}] (MB) of a VM, as NetBox stores them."""
    return {
        'vcpus': _number(vm.vcpus),
        'memory': vm.memory,
        'disks': [{'name': d.name, 'size': d.size} for d in vm.virtualdisks.order_by('name')],
    }


def ram_base():
    return getattr(settings, 'RAM_BASE_UNIT', 1000)


def disk_base():
    return getattr(settings, 'DISK_BASE_UNIT', 1000)


def to_gb(mb, base):
    """MB → GB with the base unit of NetBox (RAM_BASE_UNIT / DISK_BASE_UNIT), rounded to 0.1."""
    if mb in (None, ''):
        return None
    gb = round(mb / base, 1)
    return int(gb) if gb == int(gb) else gb


def resources_text(resources):
    """ "4 vCPU · 8 GB RAM · Hard disk 1 80 GB, Hard disk 2 200 GB" """
    if not isinstance(resources, dict):
        return ''
    parts = []
    if resources.get('vcpus') is not None:
        parts.append(_('{count} vCPU').format(count=resources['vcpus']))
    if resources.get('memory') is not None:
        parts.append(_('{gb} GB RAM').format(gb=to_gb(resources['memory'], ram_base())))
    disks = [f'{d.get("name")} {to_gb(d.get("size"), disk_base())} GB' for d in resources.get('disks') or []]
    parts.append(', '.join(disks) if disks else _('no disks'))
    return ' · '.join(parts)


def chosen_vm(value):
    from virtualization.models import VirtualMachine
    pk = object_id(value)
    return VirtualMachine.objects.filter(pk=pk).first() if pk else None


def disk_options(vm_value):
    """[(disk name, "name – size GB")] of the VM answered in the source question."""
    from virtualization.models import VirtualDisk
    pk = object_id(vm_value)
    if not pk:
        return []
    return [(d.name, f'{d.name} – {to_gb(d.size, disk_base())} GB')
            for d in VirtualDisk.objects.filter(virtual_machine_id=pk).order_by('name')]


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

TABLE_COLUMN_TYPES = ('text', 'integer', 'select', 'disk')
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
            errors.append(_('Column {name}: type must be text, integer, select or disk.').format(name=c.get('name')))
        if c.get('type') == 'disk' and not c.get('source'):
            errors.append(_('Column {name}: a disk column needs "source", the code of a virtual machine '
                            'question.').format(name=c.get('name')))
        for key in ('required_when', 'empty_when'):
            rule = c.get(key)
            if rule is not None and not (isinstance(rule, dict) and all(
                    k in names and isinstance(v, list) for k, v in rule.items())):
                errors.append(_('Column {name}: "{key}" must map other columns to lists of values.').format(
                    name=c.get('name'), key=key))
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


def column_choices(column, current=(), options=None):
    from .models import ChoiceList
    if column.get('type') == 'disk':
        values = [v for v, _label in (options or {}).get(column['name'], [])]
    elif column.get('list'):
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

    def __init__(self, definition, current=(), options=None, attrs=None):
        super().__init__(attrs)
        self.definition = definition
        self.current = current
        self.options = options or {}  # disk columns: {column: [(value, label)]}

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
                if c.get('type') in ('select', 'disk'):
                    labels_of = dict(self.options.get(c['name'], []))
                    options = format_html_join('', '<option value="{}"{}>{}</option>', (
                        (v, mark_safe(' selected') if v == current else '', labels_of.get(v, v))
                        for v in ['', *column_choices(c, [current], self.options)]))
                    cells.append(format_html(
                        '<td><select name="{}" class="form-select form-select-sm"{}>{}</select></td>',
                        field, self._hx(), options))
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

    def _hx(self):
        """The re-render attributes, when a condition refers to a column of this table."""
        return format_html_join('', ' {}="{}"', ((k, v) for k, v in self.attrs.items() if k.startswith('hx-')))


class TableField(forms.Field):
    def __init__(self, definition, current=(), options=None, **kwargs):
        self.definition = definition
        self.options = options or {}
        super().__init__(widget=TableWidget(definition, current, self.options), **kwargs)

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
                elif c.get('type') in ('select', 'disk') and v not in column_choices(c, [
                        r.get(c['name']) for r in (self.widget.current or []) if isinstance(r, dict)], self.options):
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
            errors += row_rule_errors(columns, row, label)
            rows.append(row)
        if errors:
            raise ValidationError(errors)
        if self.required and len(rows) < max(int(self.definition.get('min_rows') or 1), 1):
            raise ValidationError(_('Fill in at least the first row ({label}).').format(
                label=table_row_labels(self.definition, 1)[0]))
        return rows


def row_rule_errors(columns, row, label):
    """Columns required, or to be left empty, depending on the values of other columns of the row."""
    errors = []
    for c in columns:
        name = c.get('label') or c['name']
        filled = row.get(c['name']) not in (None, '')
        for key, wanted in (('required_when', True), ('empty_when', False)):
            rule = c.get(key) or {}
            if not any(str(row.get(other, '')) in [str(v) for v in values] for other, values in rule.items()):
                continue
            if wanted and not filled:
                errors.append(_('{row}: "{column}" is required.').format(row=label, column=name))
            elif not wanted and filled:
                errors.append(_('{row}: "{column}" must be left empty.').format(row=label, column=name))
    return errors


# ---------------------------------------------------------------- form fields

def build_field(question, current=None, raw=None):
    """
    Form field of a question. `current` is its stored answer; `raw` the answers given so far
    ({code: value}), used by object filters, disk columns and the resources of a VM.
    """
    raw = raw or {}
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
        from .models import parse_object_filter
        model = object_model(question)
        if t == Q.VIRTUAL_MACHINE and (vm := chosen_vm(raw.get(question.code))):
            common['help_text'] = ' '.join(filter(None, [
                question.help_text, _('Now: {resources}.').format(resources=resources_text(vm_resources(vm)))]))
        query_params = {field: f'${FIELD_PREFIX}{code}'
                        for field, code in parse_object_filter(question.object_filter) or []}
        return DynamicModelChoiceField(queryset=model.objects.all(), query_params=query_params or None,
                                       context=SELECTOR_CONTEXT.get((model._meta.app_label, model._meta.model_name)),
                                       **common)
    if t == Q.TABLE:
        options = {c['name']: disk_options(raw.get(c.get('source'))) for c in (question.table or {}).get('columns', [])
                   if isinstance(c, dict) and c.get('type') == 'disk'}
        return TableField(question.table, current=current if isinstance(current, list) else (), options=options,
                          **common)
    if t == Q.APPLICATIONS:
        code = tenant_code(question)
        return applications.ApplicationsField(
            tenant_id=object_id(raw.get(code)) if code else None, with_tenant=bool(code), current=current, **common)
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


def object_filter_error(question, value, raw):
    """The chosen object must match the object filter of the question (checked on the server too)."""
    from .models import parse_object_filter
    pairs = parse_object_filter(question.object_filter) or []
    if value in EMPTY or not pairs:
        return None
    lookups = {field: object_id(raw.get(code)) for field, code in pairs}
    if type(value).objects.filter(pk=value.pk, **lookups).exists():
        return None
    return _('{object} does not match the other answers ({filter}).').format(
        object=value, filter=question.object_filter)


def serialize(question, value):
    if value in EMPTY:
        return None
    if question.type == Q.VIRTUAL_MACHINE:
        return {'id': value.pk, 'display': str(value), 'resources': vm_resources(value)}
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
    data = {**data, **{q.code: applications.entries(data[q.code]) for q in questions
                       if q.type == Q.APPLICATIONS and isinstance(data.get(q.code), list)}}
    errors = {code: _('Unknown question.') for code in data if code not in known}
    kept = other_answers(template, stored, filled_by)
    own = {q.code for q in questions if q.filled_by == filled_by}
    for code in data:
        if code in known and code not in own:
            errors[code] = _('This question is answered by the executor.') if filled_by == F.REQUESTER else \
                _('This question is answered by the requester.')
    answers = {}
    raw = {**{k: v for k, v in stored.items() if k in kept}, **data} if filled_by == F.EXECUTOR else data
    context = {**stored, **data}
    for q in visible(questions, raw, filled_by):
        raw = data.get(q.code)
        if q.type == Q.TABLE and raw is not None and not isinstance(raw, list):
            errors[q.code] = _('A table answer must be a list of rows.')
            continue
        if q.type == Q.APPLICATIONS and raw is not None and not isinstance(raw, list):
            errors[q.code] = _('The applications must be a list.')
            continue
        if isinstance(raw, dict):
            raw = raw.get('id')
        field = build_field(q, stored.get(q.code), context)
        if isinstance(field, DynamicModelChoiceField):
            field = forms.ModelChoiceField(queryset=field.queryset, required=q.required)
        if filled_by == F.EXECUTOR:  # recorded a bit at a time: the required ones are checked at the verification
            field.required = False
        try:
            empty = [] if q.type in (Q.MULTISELECT, Q.TABLE, Q.APPLICATIONS) else ''
            value = field.clean(raw if raw is not None else empty)
            if q.type in Q.OBJECT_TYPES and (error := object_filter_error(q, value, context)):
                raise ValidationError(error)
            result = serialize(q, value)
            if isinstance(result, str):
                secret_filter.check(result)
        except ValidationError as exc:
            errors[q.code] = ' '.join(exc.messages)
            continue
        if result is not None:
            answers[q.code] = result
    if not errors:
        from .vm_resources import request_errors
        errors.update(request_errors(template, {**kept, **answers}))
    if errors:
        raise ValidationError(errors)
    return {**kept, **answers}


# ---------------------------------------------------------------- effects on the change

def display(value, question=None):
    if applications.is_answer(value):
        return '\n'.join(applications.display_lines(value)) if question is not None else \
            ', '.join(applications.display_lines(value, names_only=True))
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
        if result is True and item.status in (I.TODO, I.DEFERRED):
            ChecklistItem.objects.filter(pk=item.pk).update(
                status=I.NOT_APPLICABLE, auto_na=True, done_by=None, done_at=None, deferred_until=None,
                na_reason=_('From the request ({condition})').format(condition=item.na_when)[:200],
            )
        elif result is False and item.auto_na:
            ChecklistItem.objects.filter(pk=item.pk).update(status=I.TODO, auto_na=False, na_reason='')


def link_answered_objects(change):
    """Link the VM to modify (target "virtual_machine") to the change as involved, from the request on."""
    from django.contrib.contenttypes.models import ContentType

    from virtualization.models import VirtualMachine

    from .choices import ChangeObjectRoleChoices
    from .models import ChangeObject
    if change.is_final:
        return
    for q in change.template.questions.filter(target=QuestionTargetChoices.VIRTUAL_MACHINE):
        vm = VirtualMachine.objects.filter(pk=object_id(change.answers.get(q.code))).first()
        if vm is not None:
            ChangeObject.objects.get_or_create(
                change=change, object_type=ContentType.objects.get_for_model(VirtualMachine), object_id=vm.pk,
                defaults={'role': ChangeObjectRoleChoices.INVOLVED, 'object_repr': str(vm)[:200]})
