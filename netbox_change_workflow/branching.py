# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
Integration with netbox-branching (optional dependency).

Change records must never be branched: they document the process that leads to
a merge, so they live in the main schema regardless of the active branch.
Two mechanisms work together:

* a branching resolver returns False for every model of this app, so the
  database router always sends their queries to main and the tables are not
  replicated into branch schemas;
* MainSchemaMixin deactivates the branch for the whole request handled by our
  views, so side records written during the request (ObjectChange, JournalEntry)
  land in main as well.
"""
from contextlib import nullcontext

APP_LABEL = 'netbox_change_workflow'

try:
    from netbox_branching.utilities import activate_branch, deactivate_branch, register_branching_resolver
except ImportError:  # netbox-branching not installed
    activate_branch = deactivate_branch = register_branching_resolver = None


def _resolver(model):
    if model._meta.app_label == APP_LABEL:
        return False
    return None


_registered = False


def register_branching_exemption():
    global _registered
    if register_branching_resolver is not None and not _registered:
        register_branching_resolver(_resolver)
        _registered = True


def main_schema():
    """Context manager: run the enclosed code against the main schema."""
    return deactivate_branch() if deactivate_branch is not None else nullcontext()


class MainSchemaMixin:
    """View/viewset mixin: handle the whole request with no active branch."""

    def dispatch(self, request, *args, **kwargs):
        with main_schema():
            return super().dispatch(request, *args, **kwargs)


# ---------------------------------------------------------------- change <-> branch (F3)

try:
    from netbox_branching.choices import BranchStatusChoices
    from netbox_branching.models import Branch
    from netbox_branching.signals import post_merge
    from netbox_branching.utilities import BranchActionIndicator
except ImportError:  # netbox-branching not installed
    Branch = BranchStatusChoices = post_merge = BranchActionIndicator = None

BRANCH_MERGED = ('merged', 'archived')


def branching_installed():
    return Branch is not None


def get_branch(pk):
    if Branch is None or not pk:
        return None
    return Branch.objects.filter(pk=pk).first()


def change_of_branch(pk):
    """The change that owns a branch, as its current one or as one merged earlier."""
    from django.db.models import Q

    from .models import Change
    return Change.objects.filter(Q(branch_pk=pk) | Q(merged_branches__contains=[{'id': pk}])).first()


def _merge_guard(branch):
    """
    A branch linked to a change may be merged while the change is being executed or is suspended,
    whatever the state of the checklist: NetBox must show what has been done so far.
    """
    from .choices import ChangeStatusChoices as S
    with main_schema():
        change = change_of_branch(branch.pk)
    if change is not None and change.status not in (S.EXECUTING, S.SUSPENDED):
        from django.utils.translation import gettext as _
        return BranchActionIndicator(False, _(
            'The branch belongs to {change}, which is "{status}": it can be merged only while the change is being '
            'executed or is suspended.').format(change=change.number, status=change.get_status_display()))
    return BranchActionIndicator(True)


def _on_merge(sender, branch, user=None, **kwargs):
    from .workflow import link_branch_objects
    with main_schema():
        change = change_of_branch(branch.pk)
        if change is not None:
            link_branch_objects(change, branch, user)


_hooks_registered = False


def register_branch_hooks():
    global _hooks_registered
    if Branch is not None and not _hooks_registered:
        Branch.register_preaction_check(_merge_guard, 'merge')
        post_merge.connect(_on_merge, dispatch_uid='netbox_change_workflow_post_merge')
        _hooks_registered = True
