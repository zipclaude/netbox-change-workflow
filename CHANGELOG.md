# Changelog

All notable changes to this project are documented in this file.
The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/).

## [Unreleased]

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
- Translations for all the languages shipped with NetBox.
