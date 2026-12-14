# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""Reject free text that looks like a credential: only references to a vault entry belong in NetBox."""
import re

from django.core.exceptions import ValidationError
from django.utils.translation import gettext_lazy as _

from netbox.plugins import get_plugin_config

# "password: X", unless X is a reference word ("password: in the vault, entry ...")
ASSIGNMENT = r'(?i)\b(?:pass(?:word|wd)?|pwd|psw|secret|api[_-]?key|token)\s*[:=]\s*(?!(?:{words})\b)\S+'
DEFAULT_PATTERNS = (
    r'-----BEGIN [A-Z ]*PRIVATE KEY-----',
    r'\bnbt_[A-Za-z0-9]{8,}',                      # NetBox v2 API token
    r'\bAKIA[0-9A-Z]{16}\b',                       # AWS access key
    r'\b(?:ghp|gho|github_pat|glpat)[-_][A-Za-z0-9_]{16,}',  # GitHub / GitLab tokens
)


def _assignment():
    words = get_plugin_config('netbox_change_workflow', 'secret_reference_words') or []
    alternatives = [re.escape(w[:-1]) + r'\w*' if w.endswith('*') else re.escape(w) for w in words if w.strip('*')]
    return ASSIGNMENT.format(words='|'.join(alternatives) or r'(?!x)x')


def _patterns():
    extra = get_plugin_config('netbox_change_workflow', 'secret_patterns') or []
    return [re.compile(p) for p in (_assignment(), *DEFAULT_PATTERNS, *extra)]


def looks_like_secret(text):
    return bool(text) and any(p.search(text) for p in _patterns())


def check(text, field=None):
    """Raise ValidationError (on `field` if given) when the text looks like a credential."""
    if looks_like_secret(text):
        message = _('This text looks like it contains a credential: write only a reference to the vault entry, '
                    'never the secret.')
        raise ValidationError({field: message} if field else message)


def check_fields(obj, fields):
    errors = {}
    for f in fields:
        try:
            check(getattr(obj, f, ''), f)
        except ValidationError as exc:
            errors.update(exc.message_dict)
    if errors:
        raise ValidationError(errors)
