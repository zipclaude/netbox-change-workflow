# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.8.1] - 2027-01-01

### Added

- **Applications** table: name, supplier, support channel, support end date, channel of the
  updates, internal contact and, when dedicated to one customer, the tenant. Lists, forms,
  bulk operations, search, REST and GraphQL like the other tables.
- Question type `applications`: the requester picks the applications (those dedicated to a
  tenant only for that tenant, with the object filter `tenant_id=CODE`) or describes a
  missing one, which the approval of the change adds to the table with its supplier.
- **Installations**: the virtual machines of each application, on the application page, and a
  panel with the applications on the VM page. Recorded when the branch of the change is merged
  or the change is closed; by hand or with a bulk import for existing VMs.
- **Suppliers**: the vendors of netbox-lifecycle when that plugin is installed, a local table
  otherwise; setting `supplier_model` for another table, command `move_suppliers`.

### Changed

- `setup_workflow_permissions` also grants `view` on applications, suppliers and
  netbox-lifecycle vendors: run it again after the upgrade.
- Tested with NetBox 4.7.8. Migration 0010.

## [0.8.0] - 2027-01-01

### Added

- Rules of the checklist items: **requirement** (mandatory, optional, disabled), **effect on
  the next items** (none, hard, soft, deferrable) and **depends on** (earlier items or
  questions). Available in the forms, bulk import and edit, REST, GraphQL and template files
  (`requirement`, `binding`, `depends_on`). Existing items keep their behaviour.
- Item status **deferred**, with a reason and an optional date: still to be completed before
  the verification, but it stops neither the next items nor the merge.
- Change status **suspended** (`suspend`, with a reason, and `resume`), with its notification.
- A change can have further branches, one after the other: once a branch is merged a new one
  can be created or linked for the rest of the work (`merged_branches` lists the earlier ones).
- Disk changes table: `"extend_by": true` makes an extension ask for the space to add instead
  of the new size.

### Changed

- The branch of a change can be merged while the change is suspended too.
- Execution data can be saved incomplete; the required answers are still checked before the
  verification.
- "Apply in the branch" also counts the disks added by the branches merged earlier.
- Migration 0009.

## [0.7.3] - 2026-12-17

### Changed

- The change print layouts are PDF exports ("Export PDF" menu on the change), built like
  the request form of a template, so the page layout no longer depends on the browser:
  *request and approval*, *execution worksheet* and *complete record*. In the worksheet
  the executor's questions and the open checklist items are fillable fields
  (`q.<code>`, `item.<code>.outcome` with values `done`/`na`/`failed`,
  `item.<code>.evidence`, `item.<code>.by`; "." in item codes becomes "_"), still
  printable to fill in by hand. The HTML print page is removed.
- Tests read the PDFs with pypdf (test dependency only).

## [0.7.2] - 2026-12-17

### Added

- `reopen`: a rejected, closed or cancelled change can be reopened, with a reason, by
  verifiers and administrators (superusers). It goes back to the status it had before
  (a closed one to verification, clearing outcome and closure summary, which are kept in
  the journal). New field `reopen_status`, migration 0008; for changes that became final
  before this release the status is guessed (rejected → requested, closed → verifying,
  cancelled → draft). New notification "Change reopened".
- **Clone** on the change page, in any state (rejected included): a new draft with the
  template, tenant, ticket, assignee, urgency, impact, texts and the requester's answers;
  execution data, checklist and history are not copied. The new change's journal records
  its source.

### Changed

- A failed checklist item now blocks the items of the following phases, not the other
  items of its own phase, which can be done in any order.

## [0.7.1] - 2026-12-17

### Added

- Request form as a fillable PDF ("Request form (PDF)" on the change template page): the
  change fields, the requester's questions by section and the plans (template texts
  prefilled), with signature lines. Choices are radio buttons or check boxes, visible on
  paper too; lists longer than 15 values become a drop-down; table questions a grid of
  fields. Field names are stable (`q.<code>`, `q.<code>.<row>.<column>`, `change.<field>`).

### Changed

- New dependency: reportlab (pure Python, BSD licence), installed by pip with the plugin.

## [0.7.0] - 2026-12-17

### Added

- Print layouts (Print menu on the change): *request and approval* with signature lines,
  *execution worksheet* to fill in by hand (executor questions with boxes or blank lines,
  checklist with instructions, expected evidence and outcome boxes; questions hidden by the
  request left out, those depending on another executor answer marked "only if") and
  *complete record* (the former print view). The print shows the status when printed and
  page numbers where the browser supports them.

### Changed

- `reject` is available at every stage after the request (requested, approved, executing,
  verifying) and for every change type, with the reason only: to approvers, and to whoever
  works on the stage in progress. It records an approval decision only at the request;
  later rejections are in the journal and are notified to the executors as well.
- A failed checklist item blocks the other items of the same performer (the failed one can
  still be corrected); the change page shows it with a hint to reject the change.

## [0.6.0] - 2026-12-17

### Added

- Evidence validators managed as data (Changes → Evidence validators): name, pattern,
  message, valid examples checked on save, description; UI, REST and GraphQL API, search,
  changelog. Editing them follows NetBox object permissions (view only for the workflow
  roles). Migration 0007.
- Template files: optional `validators` section, imported by name (never deleted); the UI
  import requires permission to add and change validators when the file has one.

### Changed

- A checklist template item can only name a validator that exists; its form offers them as
  a list. `PLUGINS_CONFIG['evidence_validators']` is still read, after the validators in the
  database (same name: the database wins), and the validators page lists those still there.
- The example template brings its `hostname` validator.

## [0.5.0] - 2026-12-17

### Added

- **Virtual machine questions**, with the current vCPUs, memory and disks shown in the form
  and kept with the answer.
- **Object filter** on object questions (`tenant_id=A2`): the selector offers only the objects
  matching another answer, and the server checks it. Available in the question form, CSV
  import, REST API and template file (`"object_filter"`).
- **Resources of an existing VM**: question targets `virtual_machine`, `vcpus`, `memory_gb` and
  `virtual_disk_changes`; the request is checked against the VM; a "Resources of the VM" panel
  on the change page with **Apply in the branch** (repeatable); the VM is linked to the change
  from the request on and becomes *modified* at merge.
- Table questions: `disk` columns (the disks of the VM answered in another question) and
  per-row rules `required_when` / `empty_when`.
- Conditions on table columns: `E1.action = Remove` (some row), `E1.action ≠ Remove` (no row).
- Translations of the new texts in all 16 languages.

### Changed

- Question codes are letters, digits and `_` (a dot now refers to a table column).
- Template import reports a field the model refuses (too long, wrong target…) with the item
  or question concerned, instead of a traceback.

### Fixed

- Disks created from the request use NetBox's `DISK_BASE_UNIT` instead of a fixed 1000.

### Upgrading

- Run `manage.py migrate` (migration `0006`: new field `object_filter`, empty for existing
  questions).

## [0.4.1] - 2026-12-15

### Added

- Plugin metadata: author (shown on NetBox's plugin page), home page and licence.

## [0.4.0] - 2026-12-15

### Added

- **Execution data**: a template question is now *filled in by* the requester (default)
  or the executor. Executor questions are answered while the change is executing, in a
  new panel of the change page with its own form (same types, choice lists, conditions
  and credential check as the request), and printed in their own section. Required ones
  block *Send to verification*; checklist items can become not applicable from them.
  The field is available in the question form, filters, tables, CSV import, bulk edit,
  REST and GraphQL APIs and in the template file (`"filled_by": "executor"`).

### Changed

- The request form, and the `answers` field of the REST API, handle only the
  requester's questions and keep the executor's answers unchanged.

### Upgrading

- Run `manage.py migrate` (migration `0005`: existing questions become requester
  questions, so nothing changes until a template defines executor questions).

## [0.3.2] - 2026-12-14

### Fixed

- The tests of the template import page read `examples/new-vm.json`, which exists only in the
  repository: they failed when the plugin is installed as a package (as in CI). They now use
  their own specification; the example is still checked when the repository is available.
  No change to the plugin itself.

## [0.3.1] - 2026-12-14

### Fixed

- The list pages showed NetBox's default Import, Bulk edit and Bulk delete buttons without
  the views behind them: the buttons led to a missing page (`…/None`). Every list now declares
  its actions explicitly and a test checks that no button points to a missing view.

### Added

- **Import from file** on the change templates page: the JSON specification of
  `import_change_template` (questions, choice lists, checklist) uploaded or pasted in the UI,
  with dry run and prune options; same code as the management command.
- Bulk import (CSV, JSON, YAML), bulk edit and bulk delete for change templates, template items,
  template questions, choice lists and their values; bulk edit and delete for linked objects.
  Changes keep add and export only: they move through the workflow.
- List page of the choice list values.

## [0.3.0] - 2026-12-14

First public release, for NetBox 4.7.

### Added

- Change templates with checklist, default plans and title template; import from JSON.
- Request form with sections, choice lists, NetBox object selectors, tables with
  repeated rows and "shown only if" conditions; answers validated by the API too.
- Workflow `draft → requested → approved → executing → verifying → closed`, with
  standard and emergency changes, four-eyes verification and role groups.
- Checklist with evidence, evidence validators and automatic N/A from the answers.
- Linked NetBox objects and a "Changes" panel on their pages.
- In-app and email notifications; dashboard widget "My changes"; print view.
- Secret filter on free text.
- netbox-branching integration: one branch per change, merge allowed only while
  executing, objects linked automatically at merge.
- Virtual disks of a VM created inside the change's branch from the request.
- Management commands `import_change_template`, `setup_workflow_permissions`,
  `cleanup_before_uninstall`.
- GraphQL API for all the plugin models, with filters.
- Filter forms on every list view; filter sets registered with NetBox; global search for
  changes, templates, template items, questions and choice lists.
- Translations for all the languages shipped with NetBox.
- Tests based on NetBox's `utilities.testing` API, GraphQL and view test cases.

[Unreleased]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.7.3...HEAD
[0.7.3]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.7.2...v0.7.3
[0.7.2]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.7.1...v0.7.2
[0.7.1]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.7.0...v0.7.1
[0.7.0]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.4.1...v0.5.0
[0.4.1]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.4.0...v0.4.1
[0.4.0]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.3.2...v0.4.0
[0.3.2]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/zipclaude/netbox-change-workflow/releases/tag/v0.3.0
