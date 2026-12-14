# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Remove the NetBox records that point to this plugin's models, before uninstalling it.

    manage.py cleanup_before_uninstall [--dry-run]
    manage.py migrate netbox_change_workflow zero
    (then remove the plugin from PLUGINS, local_requirements.txt, pip uninstall)

Without this step, after "migrate zero" NetBox keeps notifications and journal entries
whose object type no longer has a model: the notifications page of their users and the
journal list fail with a server error (seen on NetBox 4.7.7).

Deleted: notifications, subscriptions, bookmarks, journal entries, tags and image
attachments of plugin objects; plugin object types are removed from object permissions
(permissions left without object types are deleted), and the permissions named
"Change workflow – …" are deleted. Kept: the changelog (ObjectChange), which NetBox shows
correctly also for removed models (audit trail).
Export what you need first (print view of the changes, CSV of the lists).
"""
from django.contrib.contenttypes.models import ContentType
from django.core.management.base import BaseCommand
from django.db import transaction

from extras.models import Bookmark, ImageAttachment, JournalEntry, Notification, Subscription, TaggedItem
from users.models import ObjectPermission

APP = 'netbox_change_workflow'
PERMISSION_PREFIX = 'Change workflow – '


class DryRun(Exception):
    pass


class Command(BaseCommand):
    help = 'Delete NetBox records that point to the plugin models (run before "migrate netbox_change_workflow zero")'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **options):
        try:
            with transaction.atomic():
                self.clean()
                if options['dry_run']:
                    raise DryRun
        except DryRun:
            self.stdout.write(self.style.WARNING('Dry run: nothing deleted.'))

    def clean(self):
        cts = ContentType.objects.filter(app_label=APP)
        for label, qs in (
            ('notifications', Notification.objects.filter(object_type__in=cts)),
            ('subscriptions', Subscription.objects.filter(object_type__in=cts)),
            ('bookmarks', Bookmark.objects.filter(object_type__in=cts)),
            ('journal entries', JournalEntry.objects.filter(assigned_object_type__in=cts)),
            ('tag assignments', TaggedItem.objects.filter(content_type__in=cts)),
            ('image attachments', ImageAttachment.objects.filter(object_type__in=cts)),
        ):
            count = qs.count()
            qs.delete()
            self.stdout.write(f'Deleted {count} {label}')
        named = ObjectPermission.objects.filter(name__startswith=PERMISSION_PREFIX)
        self.stdout.write(f'Deleted {named.count()} permissions "{PERMISSION_PREFIX}…"')
        named.delete()
        for perm in ObjectPermission.objects.filter(object_types__in=cts).distinct():
            perm.object_types.remove(*perm.object_types.filter(app_label=APP))
            if perm.object_types.exists():
                self.stdout.write(f'Removed the plugin object types from permission "{perm.name}"')
            else:
                self.stdout.write(f'Deleted permission "{perm.name}" (it covered only plugin objects)')
                perm.delete()
