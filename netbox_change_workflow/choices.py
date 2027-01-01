# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from django.utils.translation import gettext_lazy as _
from django.utils.translation import pgettext_lazy

from utilities.choices import ChoiceSet


class ChangeTypeChoices(ChoiceSet):
    NORMAL = 'normal'
    STANDARD = 'standard'
    EMERGENCY = 'emergency'

    CHOICES = [
        (NORMAL, _('Normal'), 'blue'),
        (STANDARD, _('Standard'), 'green'),
        (EMERGENCY, _('Emergency'), 'red'),
    ]


class ChangeStatusChoices(ChoiceSet):
    DRAFT = 'draft'
    REQUESTED = 'requested'
    APPROVED = 'approved'
    REJECTED = 'rejected'
    EXECUTING = 'executing'
    SUSPENDED = 'suspended'
    VERIFYING = 'verifying'
    CLOSED = 'closed'
    CANCELLED = 'cancelled'

    CHOICES = [
        (DRAFT, _('Draft'), 'gray'),
        (REQUESTED, _('Requested'), 'cyan'),
        (APPROVED, _('Approved'), 'blue'),
        (REJECTED, _('Rejected'), 'red'),
        (EXECUTING, _('Executing'), 'orange'),
        (SUSPENDED, _('Suspended'), 'yellow'),
        (VERIFYING, _('Verifying'), 'purple'),
        (CLOSED, _('Closed'), 'green'),
        (CANCELLED, _('Cancelled'), 'dark'),
    ]

    # States in which the record is frozen (audit trail).
    FINAL = (REJECTED, CLOSED, CANCELLED)


class ChangeOutcomeChoices(ChoiceSet):
    SUCCESS = 'success'
    FAILED = 'failed'

    CHOICES = [
        (SUCCESS, _('Successful'), 'green'),
        (FAILED, _('Failed (rolled back)'), 'red'),
    ]


class PerformerChoices(ChoiceSet):
    EXECUTOR = 'executor'
    VERIFIER = 'verifier'

    CHOICES = [
        (EXECUTOR, _('Executor')),
        (VERIFIER, _('Verifier')),
    ]


class RequirementChoices(ChoiceSet):
    """Whether a checklist item must be completed before the change can be verified and closed."""
    MANDATORY = 'mandatory'
    OPTIONAL = 'optional'
    DISABLED = 'disabled'

    CHOICES = [
        (MANDATORY, _('Mandatory'), 'blue'),
        (OPTIONAL, _('Optional'), 'gray'),
        (DISABLED, _('Disabled'), 'dark'),
    ]


class BindingChoices(ChoiceSet):
    """What an item that is still open means for the items after it."""
    NONE = 'none'
    HARD = 'hard'
    SOFT = 'soft'
    DEFERRABLE = 'deferrable'

    CHOICES = [
        (NONE, _('Not binding'), 'gray'),
        (HARD, _('Binding (hard)'), 'red'),
        (SOFT, _('Binding (soft)'), 'orange'),
        (DEFERRABLE, _('Deferrable'), 'cyan'),
    ]

    LOCKING = (HARD, SOFT)


class QuestionFilledByChoices(ChoiceSet):
    """Who answers a template question: the requester in the request, the executor while executing."""
    REQUESTER = 'requester'
    EXECUTOR = 'executor'

    CHOICES = [
        (REQUESTER, _('Requester'), 'blue'),
        (EXECUTOR, _('Executor'), 'orange'),
    ]


class ChecklistItemStatusChoices(ChoiceSet):
    TODO = 'todo'
    DONE = 'done'
    NOT_APPLICABLE = 'na'
    FAILED = 'failed'
    DEFERRED = 'deferred'

    CHOICES = [
        (TODO, _('To do'), 'gray'),
        (DONE, _('Done'), 'green'),
        (NOT_APPLICABLE, _('Not applicable'), 'blue'),
        (FAILED, _('Failed'), 'red'),
        (DEFERRED, _('Deferred'), 'yellow'),
    ]

    COMPLETE = (DONE, NOT_APPLICABLE)


class ApprovalDecisionChoices(ChoiceSet):
    APPROVED = 'approved'
    REJECTED = 'rejected'

    CHOICES = [
        (APPROVED, _('Approved'), 'green'),
        (REJECTED, _('Rejected'), 'red'),
    ]


class LevelChoices(ChoiceSet):
    """Urgency (ITIL). Labels carry a context: the Italian adjective agrees with the noun."""
    LOW = 'low'
    MEDIUM = 'medium'
    HIGH = 'high'

    CHOICES = [
        (LOW, pgettext_lazy('urgency', 'Low'), 'green'),
        (MEDIUM, pgettext_lazy('urgency', 'Medium'), 'yellow'),
        (HIGH, pgettext_lazy('urgency', 'High'), 'red'),
    ]

    RANK = {HIGH: 1, MEDIUM: 2, LOW: 3}


class ImpactChoices(LevelChoices):
    """Impact (ITIL): same values and ranks as urgency."""
    CHOICES = [
        (LevelChoices.LOW, pgettext_lazy('impact', 'Low'), 'green'),
        (LevelChoices.MEDIUM, pgettext_lazy('impact', 'Medium'), 'yellow'),
        (LevelChoices.HIGH, pgettext_lazy('impact', 'High'), 'red'),
    ]


class PriorityChoices(ChoiceSet):
    """Priority derived from urgency x impact: rank(urgency) + rank(impact) - 1."""
    CRITICAL = 1
    HIGH = 2
    MEDIUM = 3
    LOW = 4
    PLANNING = 5

    CHOICES = [
        (CRITICAL, _('Critical'), 'red'),
        (HIGH, _('High'), 'orange'),
        (MEDIUM, _('Medium'), 'yellow'),
        (LOW, _('Low'), 'green'),
        (PLANNING, _('Planning'), 'gray'),
    ]


class ChangeObjectRoleChoices(ChoiceSet):
    CREATED = 'created'
    MODIFIED = 'modified'
    REMOVED = 'removed'
    INVOLVED = 'involved'

    CHOICES = [
        (CREATED, _('Created'), 'green'),
        (MODIFIED, _('Modified'), 'blue'),
        (REMOVED, _('Removed'), 'red'),
        (INVOLVED, _('Involved'), 'gray'),
    ]


class QuestionTypeChoices(ChoiceSet):
    TEXT = 'text'
    LONGTEXT = 'longtext'
    INTEGER = 'integer'
    DATE = 'date'
    SELECT = 'select'
    MULTISELECT = 'multiselect'
    URGENCY = 'urgency'
    TENANT = 'tenant'
    SITE = 'site'
    CLUSTER = 'cluster'
    VLAN = 'vlan'
    PREFIX = 'prefix'
    USER = 'user'
    VIRTUAL_MACHINE = 'virtual_machine'
    TABLE = 'table'
    APPLICATIONS = 'applications'

    CHOICES = [
        (TEXT, _('Short text')),
        (LONGTEXT, _('Long text')),
        (INTEGER, _('Number')),
        (DATE, _('Date')),
        (SELECT, _('Selection')),
        (MULTISELECT, _('Multiple selection')),
        (URGENCY, _('Urgency')),
        (TENANT, _('Tenant')),
        (SITE, _('Site')),
        (CLUSTER, _('Cluster')),
        (VLAN, _('VLAN')),
        (PREFIX, _('Prefix')),
        (USER, _('User')),
        (VIRTUAL_MACHINE, _('Virtual machine')),
        (TABLE, _('Table (repeated rows)')),
        (APPLICATIONS, _('Applications')),
    ]

    OBJECT_TYPES = {
        TENANT: ('tenancy', 'tenant'),
        SITE: ('dcim', 'site'),
        CLUSTER: ('virtualization', 'cluster'),
        VLAN: ('ipam', 'vlan'),
        PREFIX: ('ipam', 'prefix'),
        USER: ('users', 'user'),
        VIRTUAL_MACHINE: ('virtualization', 'virtualmachine'),
    }
    CHOICE_TYPES = (SELECT, MULTISELECT)


class QuestionTargetChoices(ChoiceSet):
    """Change field that receives the answer."""
    TENANT = 'tenant'
    TICKET = 'ticket'
    URGENCY = 'urgency'
    IMPACT = 'impact'
    VIRTUAL_DISKS = 'virtual_disks'
    VIRTUAL_MACHINE = 'virtual_machine'
    VCPUS = 'vcpus'
    MEMORY_GB = 'memory_gb'
    DISK_CHANGES = 'virtual_disk_changes'

    CHOICES = [
        (TENANT, _('Tenant')),
        (TICKET, _('Ticket')),
        (URGENCY, _('Urgency')),
        (IMPACT, _('Impact')),
        (VIRTUAL_DISKS, _('Disks of the VM (table)')),
        (VIRTUAL_MACHINE, _('VM to modify')),
        (VCPUS, _('vCPUs of the VM')),
        (MEMORY_GB, _('Memory of the VM (GB)')),
        (DISK_CHANGES, _('Disk changes of the VM (table)')),
    ]

    CHANGE_FIELDS = (TENANT, TICKET, URGENCY, IMPACT)
    # Resources of an existing VM, applied inside the change's branch (vm_resources.py)
    RESOURCE_FIELDS = (VIRTUAL_MACHINE, VCPUS, MEMORY_GB, DISK_CHANGES)


class DiskActionChoices(ChoiceSet):
    """Operations of a disk changes table: the table maps its own labels to these values ("actions")."""
    ADD = 'add'
    EXTEND = 'extend'
    SHRINK = 'shrink'
    REMOVE = 'remove'

    CHOICES = [
        (ADD, _('Add')),
        (EXTEND, _('Extend')),
        (SHRINK, _('Shrink')),
        (REMOVE, _('Remove')),
    ]
