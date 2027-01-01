# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
# NetBox configuration used to run the plugin's tests (CI and local development).
# Database and Redis default to the CI services; override with environment variables.
import os

from netbox_branching.utilities import DynamicSchemaDict

ALLOWED_HOSTS = ['*']

_DATABASE = {
    'NAME': os.environ.get('DB_NAME', 'netbox'),
    'USER': os.environ.get('DB_USER', 'netbox'),
    'PASSWORD': os.environ.get('DB_PASSWORD', 'netbox'),
    'HOST': os.environ.get('DB_HOST', 'localhost'),
    'PORT': os.environ.get('DB_PORT', ''),
    'CONN_MAX_AGE': 300,
}
# netbox-branching: branch-aware database configuration
DATABASES = DynamicSchemaDict({'default': _DATABASE})
DATABASE_ROUTERS = ['netbox_branching.database.BranchAwareRouter']

REDIS = {
    name: {
        'HOST': os.environ.get('REDIS_HOST', 'localhost'),
        'PORT': int(os.environ.get('REDIS_PORT', 6379)),
        'PASSWORD': '',
        'DATABASE': db,
        'SSL': False,
    }
    for name, db in (('tasks', 0), ('caching', 1))
}

SECRET_KEY = 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'
API_TOKEN_PEPPERS = {1: 'abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789'}

PLUGINS = [
    'netbox_branching',
    # e.g. EXTRA_PLUGINS=netbox_lifecycle, to test the supplier table of another plugin
    *filter(None, os.environ.get('EXTRA_PLUGINS', '').split(',')),
    'netbox_change_workflow',
]
