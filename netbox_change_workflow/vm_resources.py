# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Change the resources of an existing VM: vCPUs, memory and disks.

The template marks its questions with targets: "virtual_machine" (the VM, a virtual machine
question), "vcpus" and "memory_gb" (number questions: the totals wanted) and
"virtual_disk_changes" (a table with the columns "action", "disk" and "gb", plus optionally
"type", "connection", "mount" and "description"; the table maps its action labels to
add / extend / shrink / remove in "actions").

The request is checked against the resources of the VM saved with the answer; while the
change is executing an executor applies it inside the change's branch. Applying again
changes nothing: totals are set, sizes are set, removed disks are already gone and the
disks added in the branches of the change are counted.

With "extend_by": true in the table, "gb" of an extend row is the space to add, not the new
size: the new size is computed from the size saved with the answer.
"""
import re

from django.core.exceptions import PermissionDenied, ValidationError
from django.db import transaction
from django.utils.translation import gettext as _

from extras.models import CustomField
from virtualization.models import VirtualDisk, VirtualMachine

from . import answers as A
from . import branching
from .choices import ChangeStatusChoices as S
from .choices import DiskActionChoices as D
from .choices import QuestionTargetChoices as T


def resource_questions(template):
    """{target: question} of the resource targets of the template."""
    return {q.target: q for q in template.questions.filter(target__in=T.RESOURCE_FIELDS)}


def _disk_rows(question, answers):
    """[(row label, action code, row)] of a disk changes table."""
    rows = answers.get(question.code)
    rows = [r for r in rows if isinstance(r, dict)] if isinstance(rows, list) else []
    actions = (question.table or {}).get('actions') or {}
    labels = A.table_row_labels(question.table or {}, len(rows))
    return [(label, actions.get(str(row.get('action', ''))), row) for label, row in zip(labels, rows)]


def _extends_by(question, action):
    """The row asks for additional space, not for a new size."""
    return action == D.EXTEND and bool((question.table or {}).get('extend_by'))


def _gb_to_mb(gb, base):
    return int(round(float(gb) * base))


def request_errors(template, answers):
    """{code: [messages]}: the requested resources against those of the VM when it was chosen."""
    qs = resource_questions(template)
    vm_q = qs.get(T.VIRTUAL_MACHINE)
    vm = answers.get(vm_q.code) if vm_q else None
    res = vm.get('resources') if isinstance(vm, dict) else None
    if not isinstance(res, dict):
        return {}
    errors = {}
    if (q := qs.get(T.VCPUS)) and answers.get(q.code) not in A.EMPTY:
        if res.get('vcpus') is not None and float(answers[q.code]) == float(res['vcpus']):
            errors[q.code] = [_('The VM already has {count} vCPU.').format(count=res['vcpus'])]
        elif int(answers[q.code]) < 1:
            errors[q.code] = [_('At least one vCPU.')]
    if (q := qs.get(T.MEMORY_GB)) and answers.get(q.code) not in A.EMPTY:
        if res.get('memory') is not None and _gb_to_mb(answers[q.code], A.ram_base()) == res['memory']:
            errors[q.code] = [_('The VM already has {gb} GB of memory.').format(
                gb=A.to_gb(res['memory'], A.ram_base()))]
        elif int(answers[q.code]) < 1:
            errors[q.code] = [_('At least 1 GB of memory.')]
    if q := qs.get(T.DISK_CHANGES):
        if messages := _disk_errors(q, answers, {d['name']: d.get('size') for d in res.get('disks') or []}):
            errors[q.code] = messages
    return errors


def _disk_errors(question, answers, sizes):
    messages, seen = [], set()
    base = A.disk_base()
    for label, action, row in _disk_rows(question, answers):
        disk, gb = row.get('disk'), row.get('gb')
        if action is None:
            messages.append(_('{row}: unknown operation "{value}".').format(row=label, value=row.get('action', '')))
            continue
        if action == D.ADD:
            if disk:
                messages.append(_('{row}: a new disk has no existing disk.').format(row=label))
            if gb in A.EMPTY:
                messages.append(_('{row}: the size of the new disk is required.').format(row=label))
            continue
        if not disk:
            messages.append(_('{row}: choose the disk.').format(row=label))
            continue
        if disk not in sizes:
            messages.append(_('{row}: the VM has no disk "{disk}".').format(row=label, disk=disk))
            continue
        if disk in seen:
            messages.append(_('{row}: "{disk}" appears in more than one row.').format(row=label, disk=disk))
        seen.add(disk)
        now = sizes[disk] or 0
        if action == D.REMOVE:
            if gb not in A.EMPTY:
                messages.append(_('{row}: a removed disk has no new size.').format(row=label))
        elif gb in A.EMPTY:
            messages.append(_('{row}: the new size is required.').format(row=label))
        elif action == D.EXTEND and not _extends_by(question, action) and _gb_to_mb(gb, base) <= now:
            messages.append(_('{row}: {gb} GB is not larger than the current {now} GB.').format(
                row=label, gb=gb, now=A.to_gb(now, base)))
        elif action == D.SHRINK and _gb_to_mb(gb, base) >= now:
            messages.append(_('{row}: {gb} GB is not smaller than the current {now} GB.').format(
                row=label, gb=gb, now=A.to_gb(now, base)))
    return messages


# ---------------------------------------------------------------- summary for the change page

def summary(change):
    """Lines "before → requested" of the request, or None when the template has no VM target."""
    qs = resource_questions(change.template)
    vm_q = qs.get(T.VIRTUAL_MACHINE)
    vm = change.answers.get(vm_q.code) if vm_q else None
    if not isinstance(vm, dict):
        return None
    res = vm.get('resources') or {}
    lines = []
    if (q := qs.get(T.VCPUS)) and change.answers.get(q.code) not in A.EMPTY:
        lines.append(_('vCPU: {before} → {after}').format(before=res.get('vcpus', '?'), after=change.answers[q.code]))
    if (q := qs.get(T.MEMORY_GB)) and change.answers.get(q.code) not in A.EMPTY:
        lines.append(_('Memory: {before} → {after} GB').format(
            before=A.to_gb(res.get('memory'), A.ram_base()) or '?', after=change.answers[q.code]))
    if q := qs.get(T.DISK_CHANGES):
        sizes = {d['name']: d.get('size') for d in res.get('disks') or []}
        for _label, action, row in _disk_rows(q, change.answers):
            now = A.to_gb(sizes.get(row.get('disk')), A.disk_base())
            if action == D.ADD:
                lines.append(_('New disk: {gb} GB').format(gb=row.get('gb')) + _extra(row))
            elif action == D.REMOVE:
                lines.append(_('Remove {disk} ({now} GB)').format(disk=row.get('disk'), now=now))
            elif _extends_by(q, action):
                after = A.to_gb((sizes.get(row.get('disk')) or 0) + _gb_to_mb(row.get('gb') or 0, A.disk_base()),
                                A.disk_base())
                lines.append(_('{disk}: {now} → {gb} GB').format(disk=row.get('disk'), now=now, gb=after)
                             + f' (+{row.get("gb")} GB)')
            else:
                lines.append(_('{disk}: {now} → {gb} GB').format(disk=row.get('disk'), now=now, gb=row.get('gb')))
    return {'vm': vm, 'before': A.resources_text(res), 'lines': lines}


def _extra(row):
    parts = [str(row[k]) for k in ('type', 'connection', 'mount', 'description') if row.get(k)]
    return f' ({" · ".join(parts)})' if parts else ''


# ---------------------------------------------------------------- applying in the branch

def check_allowed(change, user):
    from .workflow import has_action
    if not has_action(user, 'execute', change) or change.status != S.EXECUTING:
        raise PermissionDenied(_('The resources can be applied by an executor while the change is being executed.'))
    branch = change.branch
    if branch is None or not branch.ready:
        raise ValidationError(_('The change needs a branch that is ready: the resources are changed inside it.'))
    return branch


_DISK_NUMBER = re.compile(r'(\d+)\s*$')


def _next_disk_name(names):
    numbers = [int(m[1]) for n in names if (m := _DISK_NUMBER.search(n))]
    return f'Hard disk {max(numbers, default=0) + 1}'


def _created_by_change(change, branch, vm):
    """Disks of the VM created in the branch (not merged yet) or in the branches of the change merged before."""
    from django.contrib.contenttypes.models import ContentType

    from core.choices import ObjectChangeActionChoices
    earlier = [branching.get_branch(b['id']) for b in change.merged_branches]
    created = set()
    for changes in [branch.get_unmerged_changes(), *(b.get_merged_changes() for b in earlier if b is not None)]:
        created |= set(changes.filter(
            changed_object_type=ContentType.objects.get_for_model(VirtualDisk),
            action=ObjectChangeActionChoices.ACTION_CREATE).values_list('changed_object_id', flat=True))
    return vm.virtualdisks.filter(pk__in=created).count()


def _allowed(model, user, action, obj):
    if not model.objects.restrict(user, action).filter(pk=obj.pk).exists():
        raise PermissionDenied(_('You are not allowed to change {object}.').format(object=obj))


def apply(change, user):
    """Apply the request inside the branch; return the list of what was done."""
    from .vm_disks import _choice_value, fields
    from .workflow import _journal
    branch = check_allowed(change, user)
    qs = resource_questions(change.template)
    vm_q = qs.get(T.VIRTUAL_MACHINE)
    vm_pk = A.object_id(change.answers.get(vm_q.code)) if vm_q else None
    if vm_pk is None:
        raise ValidationError(_('The request does not name a virtual machine.'))
    if errors := request_errors(change.template, change.answers):
        raise ValidationError(' '.join(m for ms in errors.values() for m in ms))
    names = fields()
    cfs = {k: CustomField.objects.filter(name=v, object_types__app_label='virtualization',
                                         object_types__model='virtualdisk').first() for k, v in names.items()}
    done = []
    with branching.activate_branch(branch), transaction.atomic(using=branch.connection_name):
        vm = VirtualMachine.objects.restrict(user, 'view').filter(pk=vm_pk).first()
        if vm is None:
            raise ValidationError(_('Virtual machine not found in the branch.'))
        vm.snapshot()
        changed = False
        if (q := qs.get(T.VCPUS)) and change.answers.get(q.code) not in A.EMPTY:
            if vm.vcpus is None or float(vm.vcpus) != float(change.answers[q.code]):
                vm.vcpus = change.answers[q.code]
                changed = True
                done.append(_('vCPU: {count}').format(count=change.answers[q.code]))
        if (q := qs.get(T.MEMORY_GB)) and change.answers.get(q.code) not in A.EMPTY:
            memory = _gb_to_mb(change.answers[q.code], A.ram_base())
            if vm.memory != memory:
                vm.memory = memory
                changed = True
                done.append(_('Memory: {gb} GB').format(gb=change.answers[q.code]))
        if changed:
            vm.full_clean()
            vm.save()
            _allowed(VirtualMachine, user, 'change', vm)
        if q := qs.get(T.DISK_CHANGES):
            done += _apply_disks(q, change, branch, vm, user, cfs, _choice_value)
    if done:
        _journal(change, user, _('Resources applied in branch "{branch}" to {vm}: {done}').format(
            branch=branch.name, vm=vm.name, done='; '.join(done)))
    return done


def _apply_disks(question, change, branch, vm, user, cfs, choice_value):
    done = []
    base = A.disk_base()
    disks = {d.name: d for d in vm.virtualdisks.all()}
    already_added = _created_by_change(change, branch, vm)
    vm_q = resource_questions(change.template)[T.VIRTUAL_MACHINE]
    sizes = {d['name']: d.get('size') or 0
             for d in (change.answers[vm_q.code].get('resources') or {}).get('disks') or []}
    for _label, action, row in _disk_rows(question, change.answers):
        if action == D.ADD:
            if already_added:
                already_added -= 1
                continue
            data = {}
            if cfs['system']:
                data[cfs['system'].name] = False
            for key in ('type', 'connection'):
                if cfs[key] and (v := choice_value(cfs[key], row.get(key))):
                    data[cfs[key].name] = v
            if cfs['usage'] and row.get('mount'):
                data[cfs['usage'].name] = str(row['mount'])
            disk = VirtualDisk(virtual_machine=vm, name=_next_disk_name(disks), size=_gb_to_mb(row['gb'], base),
                               description=str(row.get('description') or '')[:200], custom_field_data=data)
            disk.full_clean()
            disk.save()
            _allowed(VirtualDisk, user, 'add', disk)
            disks[disk.name] = disk
            done.append(_('{disk} added ({gb} GB)').format(disk=disk.name, gb=row['gb']))
            continue
        disk = disks.get(row.get('disk'))
        if action == D.REMOVE:
            if disk is None:
                continue  # already removed
            _allowed(VirtualDisk, user, 'delete', disk)
            disk.snapshot()
            disk.delete()
            disks.pop(disk.name)
            done.append(_('{disk} removed').format(disk=disk.name))
            continue
        if disk is None:
            raise ValidationError(_('The VM has no disk "{disk}" in the branch.').format(disk=row.get('disk')))
        size = _gb_to_mb(row['gb'], base)
        if _extends_by(question, action):
            size += sizes.get(disk.name, 0)
            if disk.size not in (size, sizes.get(disk.name)):
                raise ValidationError(_('"{disk}" has changed since the request ({before} GB, now {now} GB): set its '
                                        'size in the branch by hand.').format(
                    disk=disk.name, before=A.to_gb(sizes.get(disk.name), base), now=A.to_gb(disk.size, base)))
        if disk.size != size:
            disk.snapshot()
            disk.size = size
            disk.full_clean()
            disk.save()
            _allowed(VirtualDisk, user, 'change', disk)
            done.append(_('{disk}: {gb} GB').format(disk=disk.name, gb=A.to_gb(size, base)))
    return done


def context(change, user):
    """Context of the "Resources of the VM" panel of the change page."""
    if not resource_questions(change.template).get(T.VIRTUAL_MACHINE):
        return {}
    data = summary(change)
    if data is None:
        return {}
    ctx = {'resources': data, 'resources_problem': None}
    vm = VirtualMachine.objects.filter(pk=A.object_id(data['vm'])).first()
    ctx['resources_now'] = A.resources_text(A.vm_resources(vm)) if vm else _('The VM no longer exists.')
    if not branching.branching_installed():
        ctx['resources_problem'] = _('netbox-branching is not installed: change the VM by hand.')
        return ctx
    try:
        check_allowed(change, user)
    except (PermissionDenied, ValidationError) as exc:
        ctx['resources_problem'] = ' '.join(exc.messages) if isinstance(exc, ValidationError) else str(exc)
    return ctx
