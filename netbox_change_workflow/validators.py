# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Named evidence validators, configured in PLUGINS_CONFIG and referenced by checklist items:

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
    return (get_plugin_config('netbox_change_workflow', 'evidence_validators') or {}).get(name)


def validate(name, value):
    if not name:
        return
    spec = get(name)
    if spec is None:
        raise ValidationError(_('Unknown evidence validator "{name}": check the plugin configuration.').format(
            name=name))
    if not re.fullmatch(spec['pattern'], (value or '').strip()):
        raise ValidationError(spec.get('message') or _('The evidence does not match the required format.'))
