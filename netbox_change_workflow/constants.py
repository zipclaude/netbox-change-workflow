# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
# Object types that can be linked to a change: form field name -> (app_label, model).
LINKABLE_MODELS = {
    'virtual_machine': ('virtualization', 'virtualmachine'),
    'device': ('dcim', 'device'),
    'tenant': ('tenancy', 'tenant'),
    'site': ('dcim', 'site'),
    'cluster': ('virtualization', 'cluster'),
    'prefix': ('ipam', 'prefix'),
    'ip_address': ('ipam', 'ipaddress'),
    'vlan': ('ipam', 'vlan'),
}

LINKABLE_MODEL_LABELS = [f'{app}.{model}' for app, model in LINKABLE_MODELS.values()]
