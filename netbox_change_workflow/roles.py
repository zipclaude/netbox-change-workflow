# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Workflow roles bound to NetBox groups through the plugin configuration:

    PLUGINS_CONFIG = {
        'netbox_change_workflow': {
            'role_groups': {
                'requester': ['Staff'],
                'approver': ['Change managers'],
                'executor': ['Operators'],
                'verifier': ['Change managers'],
            },
        },
    }

A role with groups restricts the matching permission action to their members (the
ObjectPermission is still required); a role without groups adds no restriction.
Approval and verification notifications go to the members of the approver and
verifier groups. Superusers are not restricted.
"""
import logging

from netbox.plugins import get_plugin_config
from users.models import Group, User

logger = logging.getLogger('netbox_change_workflow')

REQUESTER, APPROVER, EXECUTOR, VERIFIER = 'requester', 'approver', 'executor', 'verifier'
ROLES = (REQUESTER, APPROVER, EXECUTOR, VERIFIER)

# Permission action on Change -> role
ACTION_ROLE = {'add': REQUESTER, 'change': REQUESTER, 'approve': APPROVER, 'execute': EXECUTOR, 'verify': VERIFIER}


def group_names(role):
    names = (get_plugin_config('netbox_change_workflow', 'role_groups') or {}).get(role) or []
    return [names] if isinstance(names, str) else list(names)


def groups(role):
    names = group_names(role)
    found = Group.objects.filter(name__in=names)
    missing = set(names) - set(found.values_list('name', flat=True))
    if missing:
        logger.warning('role_groups[%s]: groups not found: %s', role, ', '.join(sorted(missing)))
    return found


def in_role(user, role):
    if not getattr(user, 'is_authenticated', False):
        return False
    if user.is_superuser:
        return True
    names = group_names(role)
    return not names or user.groups.filter(name__in=names).exists()


def members(role):
    """Active users of the role's groups (none when the role has no groups)."""
    if not group_names(role):
        return User.objects.none()
    return User.objects.filter(groups__in=groups(role), is_active=True).distinct()
