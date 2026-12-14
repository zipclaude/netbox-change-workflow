# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""Dashboard widget: the changes that need the current user."""
from django import forms
from django.db.models import Q
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from extras.dashboard.utils import register_widget
from extras.dashboard.widgets import DashboardWidget, WidgetConfigForm

from . import roles, workflow
from .choices import ChangeStatusChoices as S
from .models import Change


@register_widget
class MyChangesWidget(DashboardWidget):
    default_title = _('My changes')
    description = _('Changes to approve, assigned to me, to verify, and stalled ones')
    template_name = 'netbox_change_workflow/widgets/my_changes.html'
    default_config = {'stale_days': 7, 'max_items': 10}
    width = 6
    height = 4

    class ConfigForm(WidgetConfigForm):
        stale_days = forms.IntegerField(label=_('Stalled after (days)'), min_value=1)
        max_items = forms.IntegerField(label=_('Items per group'), min_value=1)

    def render(self, request):
        user = request.user
        if not user.is_authenticated:
            return ''
        visible = Change.objects.restrict(user, 'view').select_related('template')
        limit = self.config.get('max_items') or 10
        groups = []
        if roles.in_role(user, roles.APPROVER):
            to_approve = [c for c in visible.filter(status=S.REQUESTED, change_type='normal')
                          if workflow.has_action(user, 'approve', c)]
            groups.append((_('To approve'), to_approve[:limit], len(to_approve)))
        mine = visible.filter(assignee=user).exclude(status__in=S.FINAL)
        groups.append((_('Assigned to me'), list(mine[:limit]), mine.count()))
        if roles.in_role(user, roles.VERIFIER):
            to_verify = [c for c in visible.filter(status=S.VERIFYING)
                         if workflow.has_action(user, 'verify', c) and user.pk not in workflow.executors(c)]
            groups.append((_('To verify'), to_verify[:limit], len(to_verify)))
        since = timezone.now() - timezone.timedelta(days=self.config.get('stale_days') or 7)
        stale = visible.exclude(status__in=(*S.FINAL, S.DRAFT)).filter(last_updated__lt=since).filter(
            Q(assignee=user) | Q(requester=user))
        groups.append((_('Stalled'), list(stale[:limit]), stale.count()))
        return render_to_string(self.template_name, {'groups': groups})
