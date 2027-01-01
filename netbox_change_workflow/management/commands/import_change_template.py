# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Create or update a change template and its checklist from a JSON file.

    manage.py import_change_template template.json [--prune] [--dry-run]

File format:

    {
      "name": "New VM",
      "change_type": "normal",
      "description": "...",
      "default_impact_analysis": "...",               (optional)
      "default_implementation_plan": "...",           (optional)
      "default_rollback_plan": "...",                 (optional)
      "title_template": "New VM – {A2} – {B3|short}",  (optional)
      "validators": [                                 (optional; shared by all templates)
        {"name": "hostname", "pattern": "[a-z][a-z0-9-]{2,14}", "message": "...", "examples": ["web01"]}
      ],
      "lists": [                                      (optional; shared by all templates)
        {"name": "os", "description": "...", "values": ["Debian 13", {"value": "...", "comment": "..."}]}
      ],
      "questions": [                                  (optional: the request form)
        {"code": "A1", "section": "A. Origin", "label": "...", "help_text": "...", "type": "text",
         "list": "os" | "choices": ["Yes", "No"], "required": true, "default": "...",
         "condition": "B10 = Yes", "target": "ticket"},
        {"code": "C6", "section": "C. Sizing", "label": "Disks", "type": "table", "required": true,
         "table": {"columns": [{"name": "gb", "label": "Size", "type": "integer", "required": true,
                                "suffix": "GB"}], "first_row": "System", "row_label": "Disk", "min_rows": 1}}
      ],
      "items": [
        {"code": "1.1", "phase": "1. Intake", "title": "...", "instructions": "...",
         "performer": "executor", "evidence_required": false, "evidence_hint": "...", "na_when": "...",
         "evidence_validator": "hostname",
         "requirement": "mandatory|optional|disabled", "binding": "none|hard|soft|deferrable",
         "depends_on": "1.2, R1"},
        ...
      ]
    }

Items and questions are matched by code and positioned in file order; items and
questions missing from the file are kept unless --prune is given. List values are
matched by value; values missing from the file are deactivated (existing answers
keep them). Validators are matched by name and never deleted. Existing changes are never touched: each change holds its own copy of
the checklist and its answers.
"""

from django.core.management.base import BaseCommand, CommandError

from netbox_change_workflow.template_import import TemplateImporter, TemplateImportError


class Command(BaseCommand):
    help = 'Create or update a change template and its checklist from a JSON file'

    def add_arguments(self, parser):
        parser.add_argument('file')
        parser.add_argument('--prune', action='store_true', help='Delete template items not present in the file')
        parser.add_argument('--dry-run', action='store_true', help='Show what would change, then roll back')

    def handle(self, *args, **options):
        try:
            with open(options['file'], encoding='utf-8') as fh:
                text = fh.read()
        except OSError as exc:
            raise CommandError(f'Cannot read {options["file"]}: {exc}')
        importer = TemplateImporter()
        try:
            importer.run(importer.load(text), prune=options['prune'], dry_run=options['dry_run'])
        except TemplateImportError as exc:
            raise CommandError(str(exc))
        finally:
            styles = {'warning': self.style.WARNING, 'success': self.style.SUCCESS}
            for level, text in importer.messages:
                self.stdout.write(styles.get(level, str)(text))
