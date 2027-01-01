# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin

from netbox.plugins import PluginConfig

__version__ = '0.8.1'


class ChangeWorkflowConfig(PluginConfig):
    name = 'netbox_change_workflow'
    verbose_name = 'Change Workflow'
    description = 'Change requests with checklists, approvals and verification'
    version = __version__
    author = 'Flavio Visentin'
    # Not read by NetBox for locally installed plugins (the plugin page takes them from the online catalog);
    # kept here, as in pyproject.toml, for whoever inspects the installed configuration.
    homepage_url = 'https://github.com/zipclaude/netbox-change-workflow'
    license_type = 'Apache-2.0'
    base_url = 'change-workflow'
    min_version = '4.7.0'
    max_version = '4.7.99'
    default_settings = {
        # role -> list of NetBox group names (see roles.py)
        'role_groups': {},
        # name -> {'pattern': regex, 'message': text}; referenced by checklist items (see validators.py)
        'evidence_validators': {},
        # extra regular expressions that reject text looking like a credential (see secret_filter.py)
        'secret_patterns': [],
        # words that make "password: <word> ..." a reference to a vault entry instead of a secret
        # (a trailing * matches any word starting with it)
        'secret_reference_words': ['in', 'see', 'vault*', 'ref*'],
        # also send the workflow notifications by email (NetBox EMAIL settings, users' email address)
        'email_notifications': False,
        # custom fields of virtual disks filled when the disks are created from the request (see vm_disks.py)
        'virtual_disk_fields': {},
        # table of the suppliers of the applications, "app.model"; None: the vendors of netbox-lifecycle when
        # that plugin is installed, otherwise the suppliers of this plugin (see applications.py)
        'supplier_model': None,
    }

    def ready(self):
        super().ready()
        # Change records are process records: they must always live in main,
        # never inside a netbox-branching schema.
        from .branching import register_branching_exemption
        register_branching_exemption()

        from .notifications import register_event_types
        register_event_types()

        from .branching import register_branch_hooks
        register_branch_hooks()

        from .applications import register_signals
        register_signals()

        from . import widgets  # noqa: F401  (dashboard widget registration)


config = ChangeWorkflowConfig
