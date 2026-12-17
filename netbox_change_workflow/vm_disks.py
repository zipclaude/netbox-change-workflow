# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Create the virtual disks of a VM from the disk table of the request.

A table question with target "virtual_disks" holds one row per disk, the first being the
system disk; columns (by name): gb (size in GB), type, connection, mount, description.
The disks are created inside the change's branch, where the VM is being built, named
"Hard disk N" like vSphere (so a later RVTools alignment recognises them), with the
custom fields named in PLUGINS_CONFIG 'virtual_disk_fields' (fields that do not exist
are skipped). Disks that already exist (same name) are left untouched, so the action
can be repeated. NetBox object permissions of the user apply (add virtual disk).
"""
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from extras.models import CustomField
from netbox.plugins import get_plugin_config
from virtualization.models import VirtualDisk, VirtualMachine

from . import branching
from .answers import disk_base
from .choices import ChangeStatusChoices as S
from .choices import QuestionTargetChoices

DEFAULT_FIELDS = {'system': 'system_disk', 'type': 'disk_type', 'connection': 'disk_connection', 'usage': 'disk_usage'}


def fields():
    return {**DEFAULT_FIELDS, **(get_plugin_config('netbox_change_workflow', 'virtual_disk_fields') or {})}


def disk_question(change):
    return change.template.questions.filter(target=QuestionTargetChoices.VIRTUAL_DISKS).first()


def disk_rows(change):
    q = disk_question(change)
    rows = change.answers.get(q.code) if q else None
    return rows if isinstance(rows, list) else []


def _choice_value(cf, text):
    """The choice value of a select custom field whose label or value matches the text."""
    if cf is None or not text or cf.choice_set is None:
        return None
    for value, label in cf.choice_set.choices:
        if text.lower() in (str(value).lower(), str(label).lower()):
            return value
    return None


def candidate_vms(change, branch):
    """VMs created in the branch first, then the VMs of the change's tenant (inside the branch)."""
    from django.contrib.contenttypes.models import ContentType

    from core.choices import ObjectChangeActionChoices as A
    vm_type = ContentType.objects.get_for_model(VirtualMachine)
    with branching.activate_branch(branch):
        created = list(branch.get_unmerged_changes().filter(
            changed_object_type=vm_type, action=A.ACTION_CREATE).values_list('changed_object_id', flat=True))
        vms = list(VirtualMachine.objects.filter(pk__in=created).order_by('name'))
        if change.tenant_id:
            vms += list(VirtualMachine.objects.filter(tenant_id=change.tenant_id).exclude(pk__in=created)
                        .order_by('name')[:100])
    return vms, set(created)


def check_allowed(change, user):
    from .workflow import has_action
    branch = change.branch
    if not has_action(user, 'execute', change) or change.status != S.EXECUTING:
        raise PermissionDenied(_('Disks can be created by an executor while the change is being executed.'))
    if branch is None or not branch.ready:
        raise ValidationError(_('The change needs a branch that is ready: the disks are created inside it.'))
    if not disk_rows(change):
        raise ValidationError(_('The request has no disks.'))
    return branch


def create_disks(change, user, vm_pk):
    """Create the missing disks; return (created, skipped). Raises PermissionDenied / ValidationError."""
    from .workflow import _journal
    branch = check_allowed(change, user)
    names = fields()
    cfs = {k: CustomField.objects.filter(name=v, object_types__app_label='virtualization',
                                         object_types__model='virtualdisk').first() for k, v in names.items()}
    created, skipped = [], []
    with branching.activate_branch(branch), transaction.atomic(using=branch.connection_name):
        vm = VirtualMachine.objects.restrict(user, 'view').filter(pk=vm_pk).first()
        if vm is None:
            raise ValidationError(_('Virtual machine not found in the branch.'))
        existing = set(vm.virtualdisks.values_list('name', flat=True))
        for i, row in enumerate(disk_rows(change), start=1):
            name = f'Hard disk {i}'
            if name in existing:
                skipped.append(name)
                continue
            data = {}
            if cfs['system']:
                data[cfs['system'].name] = i == 1
            if cfs['type'] and (v := _choice_value(cfs['type'], row.get('type'))):
                data[cfs['type'].name] = v
            if cfs['connection'] and (v := _choice_value(cfs['connection'], row.get('connection'))):
                data[cfs['connection'].name] = v
            if cfs['usage'] and row.get('mount'):
                data[cfs['usage'].name] = str(row['mount'])
            disk = VirtualDisk(virtual_machine=vm, name=name, size=int(row.get('gb') or 0) * disk_base(),
                               description=str(row.get('description') or '')[:200], custom_field_data=data)
            disk.full_clean()
            disk.save()
            # NetBox object permissions (constraints included), checked as NetBox's own views do
            if not VirtualDisk.objects.restrict(user, 'add').filter(pk=disk.pk).exists():
                raise PermissionDenied(_('You are not allowed to create virtual disks for this VM.'))
            created.append(name)
    if created:
        _journal(change, user, _('Disks created from the request in branch "{branch}" for {vm}: {disks}').format(
            branch=branch.name, vm=vm.name, disks=', '.join(created)))
    return created, skipped
