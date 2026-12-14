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
         "evidence_validator": "hostname"},
        ...
      ]
    }

Items and questions are matched by code and positioned in file order; items and
questions missing from the file are kept unless --prune is given. List values are
matched by value; values missing from the file are deactivated (existing answers
keep them). Existing changes are never touched: each change holds its own copy of
the checklist and its answers.
"""
import json

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from netbox_change_workflow.branching import main_schema
from netbox_change_workflow.choices import (
    ChangeTypeChoices,
    PerformerChoices,
    QuestionTargetChoices,
    QuestionTypeChoices,
)
from netbox_change_workflow.models import (
    ChangeTemplate,
    ChecklistTemplateItem,
    ChoiceList,
    ChoiceListItem,
    TemplateQuestion,
)

TEMPLATE_FIELDS = ('change_type', 'description', 'title_template', 'default_impact_analysis',
                   'default_implementation_plan', 'default_rollback_plan')
ITEM_FIELDS = ('phase', 'title', 'instructions', 'performer', 'evidence_required', 'evidence_hint',
               'evidence_validator', 'na_when')
QUESTION_FIELDS = ('section', 'label', 'help_text', 'type', 'required', 'default', 'condition', 'target', 'table')


class DryRun(Exception):
    pass


class Command(BaseCommand):
    help = 'Create or update a change template and its checklist from a JSON file'

    def add_arguments(self, parser):
        parser.add_argument('file')
        parser.add_argument('--prune', action='store_true', help='Delete template items not present in the file')
        parser.add_argument('--dry-run', action='store_true', help='Show what would change, then roll back')

    def handle(self, *args, **options):
        try:
            with open(options['file'], encoding='utf-8') as fh:
                spec = json.load(fh)
        except (OSError, ValueError) as exc:
            raise CommandError(f'Cannot read {options["file"]}: {exc}')
        self.validate(spec)
        try:
            with main_schema(), transaction.atomic():
                self.apply(spec, options['prune'])
                if options['dry_run']:
                    raise DryRun
        except DryRun:
            self.stdout.write(self.style.WARNING('Dry run: nothing saved.'))

    def validate(self, spec):
        if not spec.get('name'):
            raise CommandError('"name" is required.')
        if spec.get('change_type', ChangeTypeChoices.NORMAL) not in ChangeTypeChoices.values():
            raise CommandError(f'Invalid change_type: {spec.get("change_type")}')
        codes = [i.get('code') for i in spec.get('items', [])]
        if not all(codes) or len(codes) != len(set(codes)):
            raise CommandError('Every item needs a unique "code".')
        for i in spec['items']:
            if not i.get('title') or not i.get('phase'):
                raise CommandError(f'Item {i["code"]}: "phase" and "title" are required.')
            if i.get('performer', PerformerChoices.EXECUTOR) not in PerformerChoices.values():
                raise CommandError(f'Item {i["code"]}: invalid performer {i.get("performer")}')
            unknown = set(i) - set(ITEM_FIELDS) - {'code'}
            if unknown:
                raise CommandError(f'Item {i["code"]}: unknown fields {sorted(unknown)}')
        list_names = {lst.get('name') for lst in spec.get('lists', [])}
        codes = [q.get('code') for q in spec.get('questions', [])]
        if not all(codes) or len(codes) != len(set(codes)):
            raise CommandError('Every question needs a unique "code".')
        for q in spec.get('questions', []):
            unknown = set(q) - set(QUESTION_FIELDS) - {'code', 'list', 'choices'}
            if unknown:
                raise CommandError(f'Question {q["code"]}: unknown fields {sorted(unknown)}')
            if q.get('type') not in QuestionTypeChoices.values():
                raise CommandError(f'Question {q["code"]}: invalid type {q.get("type")}')
            if q.get('target', '') not in ('', *QuestionTargetChoices.values()):
                raise CommandError(f'Question {q["code"]}: invalid target {q.get("target")}')
            if q.get('list') and q['list'] not in list_names and not ChoiceList.objects.filter(name=q['list']).exists():
                raise CommandError(f'Question {q["code"]}: unknown list {q["list"]}')

    def apply(self, spec, prune):
        template = ChangeTemplate.objects.filter(name=spec['name']).first()
        created = template is None
        if created:
            template = ChangeTemplate(name=spec['name'])
        else:
            template.snapshot()
        for f in TEMPLATE_FIELDS:
            if f in spec:
                setattr(template, f, spec[f])
        template.full_clean()
        template.save()
        self.stdout.write(f'{"Created" if created else "Updated"} template "{template.name}"')

        self.apply_lists(spec.get('lists', []))
        self.apply_questions(template, spec.get('questions', []), prune)

        existing = {i.code: i for i in template.items.all()}
        counts = {'created': 0, 'updated': 0, 'unchanged': 0, 'deleted': 0}
        for position, data in enumerate(spec.get('items', []), start=1):
            values = {f: data.get(f, ChecklistTemplateItem._meta.get_field(f).get_default()) for f in ITEM_FIELDS}
            values['position'] = position * 10
            item = existing.pop(data['code'], None)
            if item is None:
                item = ChecklistTemplateItem(template=template, code=data['code'], **values)
                counts['created'] += 1
            elif any(getattr(item, f) != v for f, v in values.items()):
                item.snapshot()
                for f, v in values.items():
                    setattr(item, f, v)
                counts['updated'] += 1
            else:
                counts['unchanged'] += 1
                continue
            item.full_clean()
            item.save()
        if prune:
            for item in existing.values():
                item.delete()
                counts['deleted'] += 1
        elif existing:
            self.stdout.write(self.style.WARNING(
                f'Kept {len(existing)} items not in the file (use --prune to delete): {", ".join(sorted(existing))}'
            ))
        self.stdout.write(self.style.SUCCESS(', '.join(f'{v} {k}' for k, v in counts.items())))

    def apply_lists(self, lists):
        for data in lists:
            choice_list, created = ChoiceList.objects.get_or_create(name=data['name'])
            if data.get('description', '') != choice_list.description:
                choice_list.snapshot()
                choice_list.description = data.get('description', '')
                choice_list.save()
            existing = {i.value: i for i in choice_list.items.all()}
            counts = {'created': 0, 'updated': 0, 'deactivated': 0}
            for position, value in enumerate(data.get('values', []), start=1):
                value = {'value': value} if isinstance(value, str) else value
                wanted = {'comment': value.get('comment', ''), 'is_active': True, 'position': position * 10}
                item = existing.pop(value['value'], None)
                if item is None:
                    item = ChoiceListItem(choice_list=choice_list, value=value['value'], **wanted)
                    counts['created'] += 1
                elif any(getattr(item, f) != v for f, v in wanted.items()):
                    item.snapshot()
                    for f, v in wanted.items():
                        setattr(item, f, v)
                    counts['updated'] += 1
                else:
                    continue
                item.full_clean()
                item.save()
            for item in existing.values():
                if item.is_active:
                    item.snapshot()
                    item.is_active = False
                    item.save()
                    counts['deactivated'] += 1
            self.stdout.write(f'List "{choice_list.name}": ' + ', '.join(f'{v} {k}' for k, v in counts.items()))

    def apply_questions(self, template, questions, prune):
        existing = {q.code: q for q in template.questions.all()}
        counts = {'created': 0, 'updated': 0, 'unchanged': 0, 'deleted': 0}
        for position, data in enumerate(questions, start=1):
            values = {f: data.get(f, TemplateQuestion._meta.get_field(f).get_default()) for f in QUESTION_FIELDS}
            values['position'] = position * 10
            values['choice_list'] = ChoiceList.objects.get(name=data['list']) if data.get('list') else None
            values['choices'] = '\n'.join(data.get('choices', []))
            question = existing.pop(data['code'], None)
            if question is None:
                question = TemplateQuestion(template=template, code=data['code'], **values)
                counts['created'] += 1
            elif any(getattr(question, f) != v for f, v in values.items()):
                question.snapshot()
                for f, v in values.items():
                    setattr(question, f, v)
                counts['updated'] += 1
            else:
                counts['unchanged'] += 1
                continue
            question.full_clean()
            question.save()
        if prune:
            for question in existing.values():
                question.delete()
                counts['deleted'] += 1
        elif existing:
            self.stdout.write(self.style.WARNING(
                f'Kept {len(existing)} questions not in the file (use --prune to delete): '
                f'{", ".join(sorted(existing))}'
            ))
        self.stdout.write('Questions: ' + ', '.join(f'{v} {k}' for k, v in counts.items()))
