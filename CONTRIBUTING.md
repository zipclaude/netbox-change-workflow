# Contributing

Bug reports, translations and pull requests are welcome. Please open an issue first
for larger changes, so the design can be discussed.

## Development environment

The tests run inside a NetBox checkout, with PostgreSQL and Redis:

```shell
git clone --branch v4.7.7 https://github.com/netbox-community/netbox.git
python3 -m venv venv
venv/bin/pip install -r netbox/requirements.txt tblib netboxlabs-netbox-branching pypdf
venv/bin/pip install -e /path/to/netbox-change-workflow
ln -s /path/to/netbox-change-workflow/testing/configuration_testing.py netbox/netbox/netbox/configuration.py
```

`testing/configuration_testing.py` reads `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`,
`DB_PASSWORD`, `REDIS_HOST` and `REDIS_PORT` from the environment (defaults: the
CI services on localhost). The database user needs the `CREATEDB` privilege.

```shell
cd netbox/netbox
../../venv/bin/python manage.py makemigrations netbox_change_workflow --check --dry-run
../../venv/bin/python manage.py test netbox_change_workflow.tests --keepdb
```

The API and view tests use NetBox's `utilities.testing` test cases, which also check
the number of database queries against `netbox_change_workflow/tests/query_counts.json`.
After a change that legitimately alters a query count, record the new baseline (serially):

```shell
UPDATE_QUERY_COUNTS=1 ../../venv/bin/python manage.py test netbox_change_workflow.tests --keepdb
```

## Code style

[Ruff](https://docs.astral.sh/ruff/) with the configuration in `pyproject.toml`:

```shell
ruff check netbox_change_workflow
```

Every source file starts with an SPDX header:

```python
# SPDX-License-Identifier: Apache-2.0
# SPDX-FileCopyrightText: 2026 Flavio Visentin
```

## Translations

English is the source language. The catalogues live in
`netbox_change_workflow/locale/<language>/LC_MESSAGES/django.po`. After changing
translatable strings, regenerate them **from inside the package directory** (so that
Django writes into the plugin's `locale/` and not into NetBox's own translations):

```shell
cd netbox_change_workflow
PYTHONPATH=/path/to/netbox/netbox DJANGO_SETTINGS_MODULE=netbox.settings \
  python -P -m django makemessages -l cs -l da -l de -l es -l fr -l it -l ja -l ko -l lv \
  -l nl -l pl -l pt -l ru -l tr -l uk -l zh -e html,txt,py --no-obsolete --no-location
```

Translate the new or fuzzy entries, then compile and check each catalogue:

```shell
msgfmt --check --statistics -o locale/de/LC_MESSAGES/django.mo locale/de/LC_MESSAGES/django.po
```

Both the `.po` and the compiled `.mo` files are committed. Please reuse the terms of
NetBox's own translation for your language (`netbox/translations/<language>`).
