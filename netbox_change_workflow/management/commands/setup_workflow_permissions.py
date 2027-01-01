# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Create or update the NetBox object permissions of the workflow roles, assigned to the
groups configured in PLUGINS_CONFIG['netbox_change_workflow']['role_groups'].

    manage.py setup_workflow_permissions [--dry-run] [--no-lookups]

One permission per role, named "Change workflow – <role>" (idempotent: actions, object
types and groups are set to the values below; other permissions are not touched):

    requester  change: view, add, change              (open, edit and submit changes)
    approver   change: view, approve
    executor   change: view, execute; linked objects: view, add, change, delete
    verifier   change: view, verify

Every role also gets "view" on the plugin's other models (templates, questions,
checklists, approvals, lists, linked objects). Unless --no-lookups is given, one more
permission "Change workflow – lookups" gives every role group "view" on the NetBox
objects offered by the request form selectors (tenants, sites, clusters, VLANs,
prefixes, users, virtual machines, branches, netbox-lifecycle vendors): NetBox selectors only list what the user
can see. Groups that do not exist are created.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from core.models import ObjectType
from users.models import Group, ObjectPermission

from netbox_change_workflow import roles

PREFIX = 'Change workflow – '
APP = 'netbox_change_workflow'
READ_MODELS = ('changetemplate', 'templatequestion', 'checklisttemplateitem', 'checklistitem', 'approval',
               'choicelist', 'choicelistitem', 'changeobject', 'evidencevalidator',
               'application', 'applicationinstallation', 'supplier')
ROLE_PERMISSIONS = {
    roles.REQUESTER: {'change': ['view', 'add', 'change']},
    roles.APPROVER: {'change': ['view', 'approve']},
    roles.EXECUTOR: {'change': ['view', 'execute'], 'changeobject': ['view', 'add', 'change', 'delete']},
    roles.VERIFIER: {'change': ['view', 'verify']},
}
LOOKUPS = (('tenancy', 'tenant'), ('dcim', 'site'), ('virtualization', 'cluster'), ('ipam', 'vlan'),
           ('ipam', 'prefix'), ('users', 'user'), ('virtualization', 'virtualmachine'),
           ('netbox_branching', 'branch'), ('netbox_lifecycle', 'vendor'))


class DryRun(Exception):
    pass


class Command(BaseCommand):
    help = 'Create or update the object permissions of the workflow roles for the configured groups'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')
        parser.add_argument('--no-lookups', action='store_true', help='Do not grant view on NetBox lookup objects')

    def handle(self, *args, **options):
        try:
            with transaction.atomic():
                self.apply(options['no_lookups'])
                if options['dry_run']:
                    raise DryRun
        except DryRun:
            self.stdout.write(self.style.WARNING('Dry run: nothing saved.'))

    def ensure(self, name, actions, object_types, groups):
        perm, created = ObjectPermission.objects.get_or_create(name=name, defaults={'actions': actions})
        perm.actions = actions
        perm.enabled = True
        perm.save()
        perm.object_types.set(object_types)
        perm.groups.set(groups)
        self.stdout.write(f'{"Created" if created else "Updated"} "{name}": {", ".join(actions)} on '
                          f'{len(object_types)} object types, groups {", ".join(g.name for g in groups) or "-"}')

    def apply(self, no_lookups):
        all_groups = set()
        for role in roles.ROLES:
            names = roles.group_names(role)
            if not names:
                self.stdout.write(self.style.WARNING(f'Role "{role}": no groups configured, skipped'))
                continue
            groups = []
            for n in names:
                group, created = Group.objects.get_or_create(name=n)
                if created:
                    self.stdout.write(f'Created group "{n}"')
                groups.append(group)
            all_groups.update(groups)
            for model, actions in ROLE_PERMISSIONS[role].items():
                suffix = '' if model == 'change' else f' ({model})'
                self.ensure(f'{PREFIX}{role}{suffix}', actions,
                            [ObjectType.objects.get(app_label=APP, model=model)], groups)
        if not all_groups:
            return
        read = [ObjectType.objects.get(app_label=APP, model=m) for m in READ_MODELS]
        self.ensure(f'{PREFIX}read', ['view'], read, sorted(all_groups, key=lambda g: g.name))
        if not no_lookups:
            lookups = [ot for ot in (ObjectType.objects.filter(app_label=a, model=m).first() for a, m in LOOKUPS) if ot]
            self.ensure(f'{PREFIX}lookups', ['view'], lookups, sorted(all_groups, key=lambda g: g.name))
