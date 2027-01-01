# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
"""
In-app notifications (NetBox's bell menu) for workflow events, and optionally email
(PLUGINS_CONFIG 'email_notifications': True; NetBox's EMAIL settings, users' address).

Each event type is registered with NetBox, so it shows its own label and color.
NetBox keeps one notification per (object, user): a new event on the same change
replaces the previous one and marks it unread again.
"""
import logging

from django.contrib.contenttypes.models import ContentType
from django.core.mail import send_mail
from django.db import transaction
from django.template.loader import render_to_string
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from extras.models import Notification
from netbox.context import current_request
from netbox.events import (
    EVENT_TYPE_KIND_DANGER,
    EVENT_TYPE_KIND_INFO,
    EVENT_TYPE_KIND_SUCCESS,
    EVENT_TYPE_KIND_WARNING,
    EventType,
    get_event_type,
)
from netbox.plugins import get_plugin_config
from users.models import User

from . import roles
from .choices import ChangeStatusChoices, ChangeTypeChoices

APPROVAL_REQUESTED = 'cw_approval_requested'
APPROVED = 'cw_approved'
REJECTED = 'cw_rejected'
ASSIGNED = 'cw_assigned'
VERIFICATION_REQUESTED = 'cw_verification_requested'
SENT_BACK = 'cw_sent_back'
CLOSED = 'cw_closed'
CANCELLED = 'cw_cancelled'
REOPENED = 'cw_reopened'
SUSPENDED = 'cw_suspended'

EVENT_TYPES = (
    (APPROVAL_REQUESTED, _('Change awaiting approval'), EVENT_TYPE_KIND_INFO),
    (APPROVED, _('Change approved'), EVENT_TYPE_KIND_SUCCESS),
    (REJECTED, _('Change rejected'), EVENT_TYPE_KIND_DANGER),
    (ASSIGNED, _('Change assigned to you'), EVENT_TYPE_KIND_INFO),
    (VERIFICATION_REQUESTED, _('Change awaiting verification'), EVENT_TYPE_KIND_WARNING),
    (SENT_BACK, _('Change sent back'), EVENT_TYPE_KIND_WARNING),
    (CLOSED, _('Change closed'), EVENT_TYPE_KIND_SUCCESS),
    (CANCELLED, _('Change cancelled'), EVENT_TYPE_KIND_WARNING),
    (REOPENED, _('Change reopened'), EVENT_TYPE_KIND_WARNING),
    (SUSPENDED, _('Change suspended'), EVENT_TYPE_KIND_WARNING),
)


def register_event_types():
    for name, label, kind in EVENT_TYPES:
        if get_event_type(name) is None:
            EventType(name, label, kind=kind).register()


logger = logging.getLogger('netbox_change_workflow')


def _send_emails(change, event_type, recipients, actor=None, comment=''):
    if not get_plugin_config('netbox_change_workflow', 'email_notifications'):
        return
    addresses = sorted({u.email for u in recipients if u.email})
    if not addresses:
        return
    request = current_request.get()
    url = change.get_absolute_url()
    if request is not None:
        url = request.build_absolute_uri(url)
    label = {name: label for name, label, _kind in EVENT_TYPES}.get(event_type, event_type)
    subject = f'[NetBox] {label}: {change.number} {change.title}'[:200]
    body = render_to_string('netbox_change_workflow/email/notification.txt', {
        'change': change, 'event': label, 'url': url, 'actor': actor, 'comment': comment,
    })

    def send():
        for address in addresses:  # one message per recipient: no list of colleagues in the headers
            try:
                send_mail(subject, body, None, [address])
            except Exception:  # never let mail problems break the workflow
                logger.exception('Cannot send the notification email for %s to %s', change.number, address)
    transaction.on_commit(send)


def notify(change, event_type, users, actor=None, comment=''):
    """Notify each user once, never the user who caused the event."""
    if actor is None:
        request = current_request.get()
        actor = getattr(request, 'user', None)
    actor_pk = getattr(actor, 'pk', None)
    object_type = ContentType.objects.get_for_model(change)
    recipients = {u.pk: u for u in users if u is not None and u.is_active and u.pk != actor_pk}
    for user in recipients.values():
        Notification.objects.update_or_create(
            object_type=object_type,
            object_id=change.pk,
            user=user,
            defaults={
                'event_type': event_type,
                'object_repr': Notification.get_object_repr(change),
                'created': timezone.now(),
                'read': None,
            },
        )
    _send_emails(change, event_type, recipients.values(), actor, comment)


def notify_assigned(change):
    notify(change, ASSIGNED, [change.assignee])


def notify_transition(change, name, actor, executors=(), comment=''):
    """Called by workflow.transition() after a successful transition."""
    approvers = list(roles.members(roles.APPROVER))
    verifiers = list(roles.members(roles.VERIFIER))
    people = [change.requester, change.assignee]
    executor_users = list(User.objects.filter(pk__in=executors))

    if name == 'submit':
        if change.change_type in (ChangeTypeChoices.NORMAL, ChangeTypeChoices.EMERGENCY):
            notify(change, APPROVAL_REQUESTED, approvers, actor, comment)
        if change.change_type != ChangeTypeChoices.NORMAL:
            notify(change, ASSIGNED, [change.assignee], actor, comment)
    elif name in ('approve', 'approve_late'):
        notify(change, APPROVED, people, actor, comment)
    elif name == 'reject':
        notify(change, REJECTED, [*people, *executor_users], actor, comment)
    elif name == 'to_verification':
        notify(change, VERIFICATION_REQUESTED, [u for u in verifiers if u.pk not in executors], actor, comment)
    elif name == 'suspend':
        notify(change, SUSPENDED, [*people, *executor_users], actor, comment)
    elif name == 'send_back':
        notify(change, SENT_BACK, [change.assignee, *executor_users], actor, comment)
    elif name == 'close':
        notify(change, CLOSED, [*people, *executor_users], actor, comment)
    elif name == 'cancel':
        notify(change, CANCELLED, [*people, *approvers], actor, comment)
    elif name == 'reopen':
        notify(change, REOPENED, [*people, *executor_users,
                                  *(approvers if change.status == ChangeStatusChoices.REQUESTED else ())],
               actor, comment)
