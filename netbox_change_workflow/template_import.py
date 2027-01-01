# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Create or update a change template, its questions, choice lists and checklist from a JSON
specification. Used by the management command import_change_template and by the
"Import from file" page of the change templates; the file format is documented in
management/commands/import_change_template.py.
"""
import json

from django.core.exceptions import ValidationError
from django.db import transaction

from .branching import main_schema
from .choices import (
    BindingChoices,
    ChangeTypeChoices,
    PerformerChoices,
    QuestionFilledByChoices,
    QuestionTargetChoices,
    QuestionTypeChoices,
    RequirementChoices,
)
from .conditions import referenced_code
from .models import (
    ChangeTemplate,
    ChecklistTemplateItem,
    ChoiceList,
    ChoiceListItem,
    EvidenceValidator,
    TemplateQuestion,
)

TEMPLATE_FIELDS = ('change_type', 'description', 'title_template', 'default_impact_analysis',
                   'default_implementation_plan', 'default_rollback_plan')
ITEM_FIELDS = ('phase', 'title', 'instructions', 'performer', 'evidence_required', 'evidence_hint',
               'evidence_validator', 'na_when', 'requirement', 'binding', 'depends_on')
QUESTION_FIELDS = ('section', 'label', 'help_text', 'filled_by', 'type', 'required', 'default', 'condition', 'target',
                   'table', 'object_filter')


class TemplateImportError(Exception):
    """The specification is not valid; nothing has been saved."""


class DryRun(Exception):
    pass


class TemplateImporter:
    """Validate and apply a specification. Messages are collected in `messages` as (level, text)."""

    def __init__(self):
        self.messages = []
        self.current = ''  # what is being saved, for error messages

    def info(self, text):
        self.messages.append(('info', text))

    def warning(self, text):
        self.messages.append(('warning', text))

    def success(self, text):
        self.messages.append(('success', text))

    @staticmethod
    def load(text):
        try:
            spec = json.loads(text)
        except ValueError as exc:
            raise TemplateImportError(f'Not valid JSON: {exc}')
        if not isinstance(spec, dict):
            raise TemplateImportError('The file must contain a JSON object.')
        return spec

    def run(self, spec, prune=False, dry_run=False):
        """Validate and apply in one transaction; roll back if dry_run. Returns the template (None on dry run)."""
        self.validate(spec)
        template = None
        try:
            with main_schema(), transaction.atomic():
                template = self.apply(spec, prune)
                if dry_run:
                    raise DryRun
        except DryRun:
            self.warning('Dry run: nothing saved.')
            return None
        except ValidationError as exc:
            # a field the model refuses (too long, wrong target for the type...): nothing saved
            details = '; '.join(f'{field}: {" ".join(msgs)}' for field, msgs in exc.message_dict.items()) \
                if hasattr(exc, 'error_dict') else ' '.join(exc.messages)
            raise TemplateImportError(f'{self.current}: {details}' if self.current else details)
        return template

    def validate(self, spec):
        if not spec.get('name'):
            raise TemplateImportError('"name" is required.')
        if spec.get('change_type', ChangeTypeChoices.NORMAL) not in ChangeTypeChoices.values():
            raise TemplateImportError(f'Invalid change_type: {spec.get("change_type")}')
        for v in spec.get('validators', []):
            if not isinstance(v, dict) or not v.get('name') or not v.get('pattern'):
                raise TemplateImportError('Every validator needs "name" and "pattern".')
        codes = [i.get('code') for i in spec.get('items', [])]
        if not all(codes) or len(codes) != len(set(codes)):
            raise TemplateImportError('Every item needs a unique "code".')
        for i in spec['items']:
            if not i.get('title') or not i.get('phase'):
                raise TemplateImportError(f'Item {i["code"]}: "phase" and "title" are required.')
            if i.get('performer', PerformerChoices.EXECUTOR) not in PerformerChoices.values():
                raise TemplateImportError(f'Item {i["code"]}: invalid performer {i.get("performer")}')
            for key, allowed in (('requirement', RequirementChoices), ('binding', BindingChoices)):
                if key in i and i[key] not in allowed.values():
                    raise TemplateImportError(f'Item {i["code"]}: invalid {key} {i[key]}')
            unknown = set(i) - set(ITEM_FIELDS) - {'code'}
            if unknown:
                raise TemplateImportError(f'Item {i["code"]}: unknown fields {sorted(unknown)}')
        list_names = {lst.get('name') for lst in spec.get('lists', [])}
        codes = [q.get('code') for q in spec.get('questions', [])]
        if not all(codes) or len(codes) != len(set(codes)):
            raise TemplateImportError('Every question needs a unique "code".')
        known = set(codes)
        for i in spec['items']:  # "depends on": earlier items or questions
            wrong = [c.strip() for c in i.get('depends_on', '').split(',') if c.strip() and c.strip() not in known]
            if wrong:
                raise TemplateImportError(f'Item {i["code"]}: depends on {", ".join(wrong)}, '
                                          'not an earlier item or a question')
            known.add(i['code'])
        executor_codes = {q.get('code') for q in spec.get('questions', [])
                          if q.get('filled_by') == QuestionFilledByChoices.EXECUTOR}
        for q in spec.get('questions', []):
            unknown = set(q) - set(QUESTION_FIELDS) - {'code', 'list', 'choices'}
            if unknown:
                raise TemplateImportError(f'Question {q["code"]}: unknown fields {sorted(unknown)}')
            if q.get('type') not in QuestionTypeChoices.values():
                raise TemplateImportError(f'Question {q["code"]}: invalid type {q.get("type")}')
            if q.get('target', '') not in ('', *QuestionTargetChoices.values()):
                raise TemplateImportError(f'Question {q["code"]}: invalid target {q.get("target")}')
            if q.get('list') and q['list'] not in list_names and not ChoiceList.objects.filter(name=q['list']).exists():
                raise TemplateImportError(f'Question {q["code"]}: unknown list {q["list"]}')
            filled_by = q.get('filled_by', QuestionFilledByChoices.REQUESTER)
            if filled_by not in QuestionFilledByChoices.values():
                raise TemplateImportError(f'Question {q["code"]}: invalid filled_by {filled_by}')
            if filled_by == QuestionFilledByChoices.EXECUTOR and q.get('target'):
                raise TemplateImportError(f'Question {q["code"]}: an executor question cannot have a target')
            if filled_by == QuestionFilledByChoices.REQUESTER and executor_codes & {referenced_code(q.get('condition'))}:
                raise TemplateImportError(
                    f'Question {q["code"]}: a requester question cannot depend on an executor question')

    def apply(self, spec, prune):
        template = ChangeTemplate.objects.filter(name=spec['name']).first()
        created = template is None
        self.current = f'Template "{spec["name"]}"'
        if created:
            template = ChangeTemplate(name=spec['name'])
        else:
            template.snapshot()
        for f in TEMPLATE_FIELDS:
            if f in spec:
                setattr(template, f, spec[f])
        template.full_clean()
        template.save()
        self.info(f'{"Created" if created else "Updated"} template "{template.name}"')

        self.apply_validators(spec.get('validators', []))
        self.apply_lists(spec.get('lists', []))
        self.apply_questions(template, spec.get('questions', []), prune)

        existing = {i.code: i for i in template.items.all()}
        counts = {'created': 0, 'updated': 0, 'unchanged': 0, 'deleted': 0}
        for position, data in enumerate(spec.get('items', []), start=1):
            values = {f: data.get(f, ChecklistTemplateItem._meta.get_field(f).get_default()) for f in ITEM_FIELDS}
            values['position'] = position * 10
            self.current = f'Item {data["code"]}'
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
            self.warning((
                f'Kept {len(existing)} items not in the file (use --prune to delete): {", ".join(sorted(existing))}'
            ))
        self.success((', '.join(f'{v} {k}' for k, v in counts.items())))
        return template

    def apply_validators(self, validators):
        """Validators by name: created or updated (shared by all templates, never deleted here)."""
        counts = {'created': 0, 'updated': 0, 'unchanged': 0}
        for data in validators:
            self.current = f'Validator "{data.get("name")}"'
            wanted = {f: data.get(f, '') for f in ('pattern', 'message', 'examples', 'description')}
            if isinstance(wanted['examples'], list):
                wanted['examples'] = '\n'.join(wanted['examples'])
            v = EvidenceValidator.objects.filter(name=data.get('name')).first()
            if v is None:
                v = EvidenceValidator(name=data.get('name'), **wanted)
                counts['created'] += 1
            elif any(getattr(v, f) != val for f, val in wanted.items()):
                v.snapshot()
                for f, val in wanted.items():
                    setattr(v, f, val)
                counts['updated'] += 1
            else:
                counts['unchanged'] += 1
                continue
            v.full_clean()
            v.save()
        if validators:
            self.info('Validators: ' + ', '.join(f'{v} {k}' for k, v in counts.items()))

    def apply_lists(self, lists):
        for data in lists:
            self.current = f'List "{data["name"]}"'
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
            self.info(f'List "{choice_list.name}": ' + ', '.join(f'{v} {k}' for k, v in counts.items()))

    def apply_questions(self, template, questions, prune):
        existing = {q.code: q for q in template.questions.all()}
        counts = {'created': 0, 'updated': 0, 'unchanged': 0, 'deleted': 0}
        for position, data in enumerate(questions, start=1):
            values = {f: data.get(f, TemplateQuestion._meta.get_field(f).get_default()) for f in QUESTION_FIELDS}
            values['position'] = position * 10
            values['choice_list'] = ChoiceList.objects.get(name=data['list']) if data.get('list') else None
            values['choices'] = '\n'.join(data.get('choices', []))
            self.current = f'Question {data["code"]}'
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
            self.warning((
                f'Kept {len(existing)} questions not in the file (use --prune to delete): '
                f'{", ".join(sorted(existing))}'
            ))
        self.info('Questions: ' + ', '.join(f'{v} {k}' for k, v in counts.items()))
