# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Applications installed on the systems, and the "applications" question of the request form.

The requester picks the applications from the table (those dedicated to a tenant are offered only
for that tenant) or describes the missing ones in the request. Whoever approves the change also
approves the new entries: they are created, with their supplier if needed, by the approval.

Answer format: a list of {"id": pk, "display": name} for the applications of the table and
{"display": name, "proposal": {...}} for those to add; the approval adds the "id" and keeps the
proposal as a record of what was requested.

Suppliers: the table of another plugin is used when there is one (soft dependency), the local
one otherwise. See supplier_model().
"""
import datetime

from django import forms
from django.apps import apps
from django.contrib.contenttypes.models import ContentType
from django.core.exceptions import ValidationError
from django.db import DEFAULT_DB_ALIAS
from django.db.models import Q as Where
from django.db.models.signals import post_save, pre_delete
from django.utils.html import format_html, format_html_join, mark_safe
from django.utils.text import slugify
from django.utils.translation import gettext as _

from netbox.plugins import get_plugin_config
from utilities.exceptions import AbortRequest

from . import secret_filter

LOCAL_SUPPLIER = 'netbox_change_workflow.supplier'
# Supplier tables of other plugins, used when installed: (app, model)
KNOWN_SUPPLIERS = (('netbox_lifecycle', 'netbox_lifecycle.vendor'),)

TEXT_COLUMNS = ('name', 'supplier', 'support_channel', 'update_channel', 'internal_contact', 'description')


# ---------------------------------------------------------------- suppliers

def supplier_model():
    """
    Model holding the suppliers: the "supplier_model" setting, else the table of a known plugin
    that is installed (netbox-lifecycle vendors), else the local one.
    """
    label = get_plugin_config('netbox_change_workflow', 'supplier_model')
    if not label:
        label = next((m for app, m in KNOWN_SUPPLIERS if apps.is_installed(app)), LOCAL_SUPPLIER)
    return apps.get_model(label)


def uses_local_suppliers():
    return supplier_model()._meta.label_lower == LOCAL_SUPPLIER


def find_supplier(name):
    return supplier_model().objects.filter(name__iexact=name).first() if name else None


def get_or_create_supplier(name):
    """(supplier, created) for a name, compared without case."""
    if found := find_supplier(name):
        return found, False
    model = supplier_model()
    supplier = model(name=name)
    if any(f.name == 'slug' for f in model._meta.get_fields()):
        supplier.slug = slugify(name)
    supplier.full_clean()
    supplier.save()
    return supplier, True


def _used_by(supplier):
    from .models import Application
    ct = ContentType.objects.get_for_model(supplier)
    return Application.objects.filter(supplier_type=ct, supplier_id=supplier.pk)


def _protect_supplier(sender, instance, **kwargs):
    # No foreign key can point to a table chosen at run time: the protection is here.
    if names := list(_used_by(instance).values_list('name', flat=True)[:5]):
        raise AbortRequest(_('{supplier} is the supplier of: {applications}.').format(
            supplier=instance, applications=', '.join(names)))


def _rename_supplier(sender, instance, created=False, using=None, **kwargs):
    if not created and using == DEFAULT_DB_ALIAS:  # a rename made in a branch counts once it is merged
        _used_by(instance).exclude(supplier_name=str(instance)).update(supplier_name=str(instance)[:200])


def _vm_deleted(sender, instance, using=None, **kwargs):
    if using == DEFAULT_DB_ALIAS:  # deleted in main, or by the merge of a branch
        from .models import ApplicationInstallation
        ApplicationInstallation.objects.filter(virtual_machine_id=instance.pk).delete()


def register_signals():
    # before the deletion: the change log of the installation still names the VM
    pre_delete.connect(_vm_deleted, sender=apps.get_model('virtualization.virtualmachine'),
                       dispatch_uid='netbox_change_workflow_vm_delete')
    for model in {supplier_model(), apps.get_model(LOCAL_SUPPLIER)}:
        uid = f'netbox_change_workflow_{model._meta.label_lower}'
        pre_delete.connect(_protect_supplier, sender=model, dispatch_uid=f'{uid}_delete')
        post_save.connect(_rename_supplier, sender=model, dispatch_uid=f'{uid}_save')


# ---------------------------------------------------------------- answers

def available(tenant_id=None, keep=()):
    """Active applications for a tenant: the general ones and its own; `keep`: ids always included."""
    from .models import Application
    allowed = Where(tenant=None)
    if tenant_id:
        allowed |= Where(tenant_id=tenant_id)
    return Application.objects.filter((Where(is_active=True) & allowed) | Where(pk__in=keep)).select_related('tenant')


def _pk(value):
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def entries(values):
    """
    Entries of the answer from any input: ids (form, API), {"id": ...} and {"proposal": {...}}.
    Blank proposals are dropped; the names of the applications are filled in.
    """
    from .models import Application
    if values in (None, ''):
        return []
    result = []
    for value in values if isinstance(values, (list, tuple)) else [values]:
        if isinstance(value, dict) and value.get('id') in (None, ''):
            proposal = value.get('proposal')
            if isinstance(proposal, dict):
                row = {k: '' if v is None else str(v).strip() for k, v in proposal.items()}
                if any(row.values()):
                    result.append({'display': row.get('name', ''), 'proposal': row})
            else:
                result.append({'id': None, 'display': str(value.get('display', ''))})
        elif value not in (None, ''):
            raw = value.get('id') if isinstance(value, dict) else value
            result.append({'id': _pk(raw), 'display': str(raw)})
    names = dict(Application.objects.filter(pk__in=[e['id'] for e in result if e.get('id')])
                 .values_list('pk', 'name'))
    return [{**e, 'display': names.get(e['id'], e['display'])} if e.get('id') else e for e in result]


def columns(with_tenant):
    """Fields of a new application: (name, label, input type)."""
    return [
        ('name', _('Name'), 'text'),
        ('supplier', _('Supplier'), 'supplier'),
        *([('dedicated', _('Used by'), 'dedicated')] if with_tenant else []),
        ('support_channel', _('Support channel'), 'text'),
        ('support_end', _('Support end date'), 'date'),
        ('update_channel', _('Update channel'), 'text'),
        ('internal_contact', _('Internal contact'), 'text'),
        ('description', _('Description'), 'text'),
    ]


class ApplicationsWidget(forms.Widget):
    """A multiple selection of applications and, folded, the data of those missing from the table."""

    def __init__(self, options, with_tenant, attrs=None):
        super().__init__(attrs)
        self.options = options  # [(pk, label)]
        self.with_tenant = with_tenant

    def value_from_datadict(self, data, files, name):
        return posted(data, name)

    def value_omitted_from_data(self, data, files, name):
        from .answers import rows_from
        return name not in data and not rows_from(data, name)

    def render(self, name, value, attrs=None, renderer=None):
        found = entries(value)
        chosen = {e['id'] for e in found if e.get('id')}
        rows = [e['proposal'] for e in found if not e.get('id') and e.get('proposal')]
        hx = format_html_join('', ' {}="{}"', ((k, v) for k, v in self.attrs.items() if k.startswith('hx-')))
        if hx:  # wait, so that several applications can be picked in a row before the form re-renders
            hx = format_html('{} hx-trigger="change delay:1s"', hx)
        options = format_html_join('', '<option value="{}"{}>{}</option>', (
            (pk, mark_safe(' selected') if pk in chosen else '', label) for pk, label in self.options))
        select = format_html('<select name="{}" id="id_{}" class="form-select" multiple{}>{}</select>',
                             name, name, hx, options) if self.options else \
            format_html('<div class="text-muted small mb-1">{}</div>', _('No applications in the table yet.'))
        suppliers = format_html('<datalist id="id_{}-suppliers">{}</datalist>', name, format_html_join(
            '', '<option value="{}"></option>',
            ((n,) for n in supplier_model().objects.order_by('name').values_list('name', flat=True))))
        blocks = [self._block(name, i, row, hx) for i, row in enumerate([*rows, {}])]
        return format_html(
            '{}<details class="mt-2"{}><summary class="text-primary">{}</summary>'
            '<div class="form-text mb-2">{}</div>{}{}</details>',
            select, mark_safe(' open') if rows else '', _('Not in the list? Add an application'),
            _('It is added to the applications when the change is approved.'), mark_safe(''.join(blocks)), suppliers)

    def _block(self, name, index, row, hx):
        # hx-preserve: a re-render keeps the inputs as they are in the page, with what is being typed meanwhile
        cells = []
        for column, label, kind in columns(self.with_tenant):
            field = f'{name}-{index}-{column}'
            current = row.get(column) or ''
            if kind == 'dedicated':
                control = format_html(
                    '<select name="{}" id="id_{}" class="form-select form-select-sm no-ts" '
                    'hx-preserve="true"><option value="">{}</option>'
                    '<option value="yes"{}>{}</option></select>', field, field, _('All tenants'),
                    mark_safe(' selected') if current else '', _('Only the tenant of this request'))
            else:
                extra = hx if column == 'name' else ''
                if kind == 'supplier':
                    extra = format_html(' list="id_{}-suppliers"', name)
                control = format_html(
                    '<input type="{}" name="{}" id="id_{}" value="{}" maxlength="200" autocomplete="off" '
                    'class="form-control form-control-sm" hx-preserve="true"{}>',
                    'date' if kind == 'date' else 'text', field, field, current, extra)
            cells.append(format_html('<div class="col-md-6"><label class="form-label small mb-0" for="id_{}">{}{}'
                                     '</label>{}</div>', field, label, ' *' if column == 'name' else '', control))
        return format_html('<div class="row g-2 border rounded mx-0 mb-2 pb-2">{}</div>', mark_safe(''.join(cells)))


def posted(data, name):
    """The answer in form data, or in the query string of a re-render; None when the field is not there."""
    from .answers import rows_from
    rows = rows_from(data, name)
    if name not in data and not rows:
        return None
    known = data.getlist(name) if hasattr(data, 'getlist') else data.get(name) or []
    return entries([*(known if isinstance(known, (list, tuple)) else [known]), *({'proposal': r} for r in rows)])


class ApplicationsField(forms.Field):
    """`tenant_id`: tenant of the request; `with_tenant`: whether the question knows it at all."""

    def __init__(self, tenant_id=None, with_tenant=False, current=(), **kwargs):
        self.tenant_id = tenant_id
        self.with_tenant = with_tenant
        self.queryset = available(tenant_id, keep=[e['id'] for e in entries(current) if e.get('id')])
        super().__init__(widget=ApplicationsWidget([(a.pk, a.label) for a in self.queryset], with_tenant), **kwargs)

    def clean(self, value):
        found = entries(value)
        errors, result, names = [], [], set()
        offered = {a.pk: a for a in self.queryset}
        for entry in found:
            if entry.get('proposal') is not None and not entry.get('id'):
                proposal, problems = self._clean_proposal(entry['proposal'])
                name = proposal.get('name', '').lower()
                if name and name in names:
                    problems.append(_('{name} is entered more than once.').format(name=proposal['name']))
                names.add(name)
                errors += problems
                result.append({'display': proposal.get('name', ''), 'proposal': proposal})
            elif entry.get('id') not in offered:
                errors.append(_('{name} is not an application available for this tenant.').format(
                    name=entry['display']))
            elif entry['id'] not in [e.get('id') for e in result]:
                result.append({'id': entry['id'], 'display': offered[entry['id']].name})
        if errors:
            raise ValidationError(errors)
        if self.required and not result:
            raise ValidationError(self.error_messages['required'], code='required')
        return result

    def _clean_proposal(self, row):
        from .models import Application
        errors = []
        clean = {c: row[c] for c in TEXT_COLUMNS if row.get(c)}
        label = clean.get('name') or _('New application')
        if not clean.get('name'):
            errors.append(_('The name of the new application is required.'))
        for column, text in clean.items():
            limit = supplier_model()._meta.get_field('name').max_length if column == 'supplier' else \
                Application._meta.get_field(column).max_length
            if limit and len(text) > limit:
                errors.append(_('{name}: text longer than {limit} characters.').format(name=label, limit=limit))
            if secret_filter.looks_like_secret(text):
                errors.append(_('{name}: a text looks like a credential.').format(name=label))
        if row.get('support_end'):
            try:
                clean['support_end'] = datetime.date.fromisoformat(row['support_end']).isoformat()
            except ValueError:
                errors.append(_('{name}: the support end date must be YYYY-MM-DD.').format(name=label))
        if row.get('dedicated', '').lower() in ('yes', 'true', '1'):
            if self.tenant_id:
                clean['dedicated'] = True
            else:
                errors.append(_('{name}: choose the tenant of the request first.').format(name=label))
        if clean.get('name') and _existing(clean['name'], self.tenant_id):
            errors.append(_('{name} is already among the applications: choose it from the list.').format(name=label))
        return clean, errors


def _existing(name, tenant_id):
    """An application the tenant can use, active or not, with this name; its own one first."""
    from .models import Application
    found = Application.objects.filter(name__iexact=name).filter(Where(tenant=None) | Where(tenant_id=tenant_id or 0))
    return found.order_by('tenant_id').first()  # NULLs last in PostgreSQL


def is_answer(value):
    """Whether a stored value is the answer to an applications question (not the rows of a table)."""
    return isinstance(value, list) and bool(value) and all(
        isinstance(e, dict) and 'display' in e and ('id' in e or 'proposal' in e) for e in value)


def display_lines(value, names_only=False):
    """One line per application; the new ones with all their data, for whoever approves."""
    lines = []
    for entry in value:
        proposal = entry.get('proposal')
        if names_only or not proposal:
            lines.append(str(entry['display']))
            continue
        parts = []
        for column, label, kind in columns(with_tenant=True):
            if column != 'name' and proposal.get(column):
                parts.append(f'{label}: ' + (
                    _('Only the tenant of this request') if kind == 'dedicated' else str(proposal[column])))
        state = _('added by this change') if entry.get('id') else _('to be added')
        lines.append(f'{entry["display"]} ({state})' + (' – ' + ' · '.join(parts) if parts else ''))
    return lines


# ---------------------------------------------------------------- approval

def _answers(change):
    from .choices import QuestionTypeChoices
    for q in change.template.questions.filter(type=QuestionTypeChoices.APPLICATIONS):
        value = (change.answers or {}).get(q.code)
        if is_answer(value):
            yield q, value


def pending(change):
    """
    Applications the approval is going to add: [{"name", "supplier", "new_supplier"}].
    """
    result = []
    for _q, value in _answers(change):
        for entry in value:
            if entry.get('proposal') and not entry.get('id'):
                supplier = entry['proposal'].get('supplier', '')
                result.append({'name': entry['display'], 'supplier': supplier,
                               'new_supplier': bool(supplier) and find_supplier(supplier) is None})
    return result


def add_proposed(change):
    """
    Create the applications proposed in the request, and their suppliers, and refer to them in the
    answers (the caller saves the change). Returns the lines for the journal. An application added
    meanwhile by another change is used as it is.
    """
    from .answers import object_id
    from .models import Application, parse_object_filter
    lines, updated = [], dict(change.answers or {})
    for q, value in _answers(change):
        filters = dict(parse_object_filter(q.object_filter) or []) if q.object_filter else {}
        tenant_id = object_id(updated.get(filters.get('tenant_id')))
        result = []
        for entry in value:
            proposal = entry.get('proposal')
            if entry.get('id') or not proposal:
                result.append(entry)
                continue
            application = _existing(proposal['name'], tenant_id)
            if application is None:
                supplier = None
                if proposal.get('supplier'):
                    supplier, created = get_or_create_supplier(proposal['supplier'])
                    if created:
                        lines.append(_('Supplier added: {name}').format(name=supplier))
                application = Application(
                    tenant_id=tenant_id if proposal.get('dedicated') else None, supplier=supplier,
                    support_end=datetime.date.fromisoformat(proposal['support_end'])
                    if proposal.get('support_end') else None,
                    **{c: proposal.get(c, '') for c in TEXT_COLUMNS if c != 'supplier'})
                application.full_clean()
                application.save()
                lines.append(_('Application added: {name}').format(name=application))
            result.append({**entry, 'id': application.pk, 'display': application.name})
        updated[q.code] = result
    change.answers = updated
    return lines


# ---------------------------------------------------------------- installations

def record_installations(change):
    """
    Record the applications of the request on the VMs of the change: those it created, else the VM to
    modify. Called after each merge and at the closure (for the VMs linked by hand); a VM that already
    has installations recorded by this change is left as it is, corrections included.
    Returns the new installations.
    """
    from virtualization.models import VirtualMachine

    from .answers import object_id
    from .choices import ChangeObjectRoleChoices, QuestionTargetChoices
    from .models import Application, ApplicationInstallation
    ids = [e['id'] for _q, value in _answers(change) for e in value if e.get('id')]
    if not ids:
        return []
    vms = set(change.linked_objects.filter(
        object_type=ContentType.objects.get_for_model(VirtualMachine), role=ChangeObjectRoleChoices.CREATED
    ).values_list('object_id', flat=True))
    if not vms:
        vms = {object_id(change.answers.get(q.code)) for q in change.template.questions.filter(
            target=QuestionTargetChoices.VIRTUAL_MACHINE)}
    done = set(ApplicationInstallation.objects.filter(change=change).values_list('virtual_machine_id', flat=True))
    result = []
    for vm in VirtualMachine.objects.filter(pk__in=vms - done - {None}).order_by('name'):
        for application in Application.objects.filter(pk__in=ids):
            installation, created = ApplicationInstallation.objects.get_or_create(
                application=application, virtual_machine=vm, defaults={'change': change})
            if created:
                result.append(installation)
    return result
