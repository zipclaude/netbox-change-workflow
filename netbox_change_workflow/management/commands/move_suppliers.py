# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Point the applications to the supplier table in use (see applications.supplier_model), e.g. after
installing netbox-lifecycle or changing the "supplier_model" setting.

    manage.py move_suppliers [--dry-run]

Suppliers are matched by name and created when missing; the old ones are not deleted.
"""
from django.core.management.base import BaseCommand
from django.db import transaction

from netbox_change_workflow.applications import get_or_create_supplier, supplier_model
from netbox_change_workflow.branching import main_schema
from netbox_change_workflow.models import Application


class Command(BaseCommand):
    help = 'Point the applications to the supplier table in use'

    def add_arguments(self, parser):
        parser.add_argument('--dry-run', action='store_true')

    def handle(self, *args, **options):
        model = supplier_model()
        moved = 0
        with main_schema(), transaction.atomic():
            for application in Application.objects.exclude(supplier_name=''):
                if isinstance(application.supplier, model):
                    continue
                supplier, created = get_or_create_supplier(application.supplier_name)
                application.supplier = supplier
                application.save()
                moved += 1
                self.stdout.write(f'{application}: {supplier}' + (' (new)' if created else ''))
            if options['dry_run']:
                transaction.set_rollback(True)
        self.stdout.write(f'{moved} applications now refer to {model._meta.label}'
                          + (' (dry run: nothing saved)' if options['dry_run'] else ''))
