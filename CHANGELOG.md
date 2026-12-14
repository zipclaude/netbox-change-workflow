# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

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

[Unreleased]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.3.2...HEAD
[0.3.2]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.3.1...v0.3.2
[0.3.1]: https://github.com/zipclaude/netbox-change-workflow/compare/v0.3.0...v0.3.1
[0.3.0]: https://github.com/zipclaude/netbox-change-workflow/releases/tag/v0.3.0
