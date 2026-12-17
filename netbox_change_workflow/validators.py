# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Named evidence validators referenced by checklist items. They are managed as data
(Changes → Evidence validators); those in PLUGINS_CONFIG are still accepted, and one
with the same name in the database takes precedence:

    'evidence_validators': {
        'hostname': {'pattern': r'[a-z][a-z0-9-]{2,14}', 'message': 'Not a valid host name'},
    }

The evidence of an item with a validator must match the pattern (stripped, full match)
to be marked done; the check is repeated when the change is sent to verification.
"""
import re

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from netbox.plugins import get_plugin_config


def get(name):
    """{'pattern', 'message'} of the validator, or None."""
    from .models import EvidenceValidator
    v = EvidenceValidator.objects.filter(name=name).first() if name else None
    if v is not None:
        return {'pattern': v.pattern, 'message': v.message}
    return configured().get(name)


def configured():
    return get_plugin_config('netbox_change_workflow', 'evidence_validators') or {}


def names():
    """Every validator name, from the database and the configuration."""
    from .models import EvidenceValidator
    return sorted(set(EvidenceValidator.objects.values_list('name', flat=True)) | set(configured()))


def validate(name, value):
    if not name:
        return
    spec = get(name)
    if spec is None:
        raise ValidationError(_('Unknown evidence validator "{name}": define it under Changes → Evidence validators.').format(
            name=name))
    if not re.fullmatch(spec['pattern'], (value or '').strip()):
        raise ValidationError(spec.get('message') or _('The evidence does not match the required format.'))
