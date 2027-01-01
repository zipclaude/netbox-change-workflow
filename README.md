# NetBox Change Workflow

A [NetBox](https://github.com/netbox-community/netbox) plugin for IT change management:
change requests created from templates, with a request form, a checklist, approval,
execution and four-eyes verification, all inside NetBox and linked to the objects
they touch.

Optional integration with [netbox-branching](https://github.com/netboxlabs/netbox-branching):
a change can own branches, merged only while the change is being executed or is
suspended, and the objects created or modified in it are linked to the change at merge.

## Features

- **Change templates**: kinds of change (normal, standard, emergency) with a checklist,
  default impact analysis, implementation and rollback plans, and a title template.
- **Request form**: per-template questions grouped in sections (text, number, date,
  selection from a choice list, NetBox objects such as tenant, site, cluster, VLAN,
  prefix, user and virtual machine, and tables with repeated rows), with "shown only
  if" conditions. Object selectors can be filtered by another answer (e.g. the VMs of
  the chosen tenant).
  The form re-renders through NetBox's own HTMX mechanism: no custom JavaScript.
- **Execution data**: questions answered by the executor while executing (the
  products and options chosen, the platform, the licences used…), with the same
  types and conditions; required ones are checked before verification.
- **Checklist**: each change copies the checklist of its template. Items are done
  (with evidence, optionally validated by a regular expression), not applicable
  (with a reason, or automatically from the answers), deferred or failed. Each item is
  mandatory, optional or disabled; it can hold back the next ones (hard or soft), be
  deferrable, and depend on other items or on answers.
- **Work in stages**: what is done can be merged at any time, the rest is deferred or the
  change suspended; a further branch follows for the remaining work.
- **Workflow**: `draft → requested → approved → executing → verifying → closed`,
  plus `suspended` (from executing and back), `rejected` and `cancelled`. Emergency changes are approved retroactively.
  Whoever executed checklist items cannot verify the change (four-eyes principle).
  A change can be rejected at any stage after the request, with the reason only: by
  approvers, and by whoever works on the stage in progress (executors while it is approved
  or executing, and at the request of standard and emergency changes; verifiers while
  verifying). A failed checklist item blocks the following phases until it is corrected
  or the change is rejected. Verifiers and administrators can reopen a final change; any
  change, rejected ones included, can be cloned into a new draft.
- **Roles**: requester, approver, executor and verifier, mapped to NetBox groups in
  the plugin configuration, on top of NetBox object permissions with the custom
  actions `approve`, `execute` and `verify`.
- **Linked objects**: VMs, devices, tenants, sites, clusters, prefixes, IP addresses
  and VLANs created, modified, removed or involved in a change; a "Changes" panel on
  their pages.
- **Notifications**: NetBox in-app notifications with their own event types, and
  optionally email.
- **Secret filter**: free text that looks like a credential (passwords, private
  keys, API tokens) is rejected; only references to a vault entry are accepted.
- **PDF exports** of a change: *request and approval* (with signature lines),
  *execution worksheet* (fillable, also to print and fill in by hand when working
  offline) and *complete record* (journal included, for the archive); a fillable PDF
  request form for each change template.
- **Dashboard widget** "My changes": to approve, assigned to me, to verify, stalled.
- **Applications**: a table of the applications installed on the systems (supplier, support
  channel and end date, internal contact, dedicated tenant). The requester picks them, or
  describes a missing one, which the approval of the change adds to the table. Each
  application lists the virtual machines it is installed on, and each VM its applications.
- **VM disks from the request**: a disk table in the request creates the virtual
  disks of the VM inside the change's branch.
- **Resources of an existing VM**: a request picks a VM and asks for vCPUs, memory
  and disk changes (add, extend, shrink, remove); it is checked against the VM, and
  an executor applies it inside the change's branch.
- **REST and GraphQL APIs** for changes, checklists, approvals, linked objects, templates, questions,
  choice lists, applications and suppliers; workflow transitions through the REST API.
- Translated into all the languages shipped with NetBox.

## Compatibility

| NetBox version | Plugin version |
|----------------|----------------|
| 4.7.x          | 0.3.x – 0.8.x  |

Python 3.12 or later. Besides NetBox, the plugin needs reportlab (pure Python, installed
by pip with the plugin) for the PDF request form; netbox-branching (1.2 or later) is
optional.

## Installing

The plugin is not published on PyPI yet: install it from this repository.

```shell
cd /opt/netbox
sudo git clone https://github.com/zipclaude/netbox-change-workflow.git plugins-src/netbox-change-workflow
sudo /opt/netbox/venv/bin/pip install /opt/netbox/plugins-src/netbox-change-workflow
```

So that NetBox's `upgrade.sh`, which rebuilds the virtual environment, reinstalls the
plugin, add it to `local_requirements.txt`:

```shell
echo /opt/netbox/plugins-src/netbox-change-workflow | sudo tee -a /opt/netbox/local_requirements.txt
```

Enable the plugin in `configuration.py` (see [Configuration](#configuration)):

```python
PLUGINS = [
    'netbox_change_workflow',
]
```

Apply the migrations, collect the static files and restart NetBox:

```shell
cd /opt/netbox/netbox
sudo /opt/netbox/venv/bin/python manage.py migrate netbox_change_workflow
sudo /opt/netbox/venv/bin/python manage.py collectstatic --no-input
sudo systemctl restart netbox netbox-rq
```

Then create the role permissions and import a template (see [Management commands](#management-commands)):

```shell
sudo /opt/netbox/venv/bin/python manage.py setup_workflow_permissions
sudo /opt/netbox/venv/bin/python manage.py import_change_template /opt/netbox/plugins-src/netbox-change-workflow/examples/new-vm.json
```

## Configuration

All settings are optional; the values below are the defaults unless noted.

```python
PLUGINS_CONFIG = {
    'netbox_change_workflow': {
        # Workflow roles -> NetBox groups. A role with groups restricts its permission
        # action to their members (the object permission is still required) and receives
        # the notifications of that role. A role without groups adds no restriction.
        # requester = add/change, approver = approve, executor = execute, verifier = verify.
        'role_groups': {},  # e.g. {'approver': ['Change managers'], 'executor': ['Operators'], ...}

        # Evidence validators are managed in the UI (Changes → Evidence validators, see
        # below). Validators defined here are still accepted; one with the same name in
        # the UI takes precedence. Kept for compatibility with releases before 0.6.0.
        'evidence_validators': {},  # e.g. {'hostname': {'pattern': r'[a-z][a-z0-9-]{2,14}',
                                    #                    'message': 'Not a valid host name'}}

        # Extra regular expressions rejected as credentials (built-in ones in secret_filter.py).
        'secret_patterns': [],
        # Words that turn "password: <word> ..." into a reference instead of a secret;
        # a trailing * matches any word starting with it.
        'secret_reference_words': ['in', 'see', 'vault*', 'ref*'],

        # Also send the notifications by email (NetBox EMAIL settings, the users' addresses).
        'email_notifications': False,

        # Custom fields of virtual disks filled when the disks are created from the request.
        # Missing custom fields are skipped. Defaults:
        'virtual_disk_fields': {'system': 'system_disk', 'type': 'disk_type',
                                'connection': 'disk_connection', 'usage': 'disk_usage'},

        # Table of the suppliers of the applications, as "app.model" (it needs a "name" field).
        # None: the vendors of netbox-lifecycle if installed, else the plugin's own suppliers.
        'supplier_model': None,
    },
}
```

Users who pick an assignee or link objects need the `view` permission on users and on
the linked object types: NetBox selectors only offer what the user can see.
`setup_workflow_permissions` grants these to the role groups.

## Usage

### Request form and conditions

A template can define questions, each with a code (`A1`, `B2`…), a section and a type.
Choice lists are data (menu **Changes → Choice lists**): inactive values are no longer
offered, existing answers keep them.

Conditions decide whether a question is shown and whether a checklist item becomes
not applicable automatically:

| Condition      | Meaning                                       |
|----------------|-----------------------------------------------|
| `B10 = Yes`    | equal (for a multi-valued answer: contains)   |
| `D7 ≠ None`    | different (`!=` is accepted as well)          |
| `B5 empty`     | not answered (`vuoto` is accepted as well)    |
| `B5 not empty` | answered (`non vuoto` is accepted as well)    |

An unanswered or hidden question makes `=` and `≠` false. Conditions outside this
grammar are kept as text and the item stays manual.

A column of a table question is referenced as `CODE.column`: `E1.action = Remove`
holds when some row has that value, `E1.action ≠ Remove` when no row has it (also
when the table is empty or hidden), `E1.disk not empty` when some row fills the
column. Question codes are letters, digits and `_`.

Table columns are `text`, `integer`, `select` (with `choices` or a `list`) or `disk`
(the disks of the VM answered in the question named by `source`). A column can be
`required_when` or must stay empty (`empty_when`) depending on other columns of the
row, e.g. `"required_when": {"action": ["Extend", "Shrink"]}`.

An object question can have an **object filter**, `field=CODE` pairs separated by
commas: `tenant_id=A2` offers only the objects of the tenant answered in A2 (the
selector reads the other field directly, and the server checks it again).

Answers are stored in the change, validated by the API as well, and can fill change
fields (tenant, ticket, urgency, impact) and the title (`title_template`, with `{A1}`
or `{A1|short}`). They can be changed until the change is approved.

### Applications

**Changes → Applications** lists the applications installed on the systems beyond what the
support of the operating system covers: name, supplier, support channel, support end date,
channel of the updates, internal contact and, for an application dedicated to one customer,
its tenant.

A question of type `applications` lets the requester pick one or more of them. With the
object filter `tenant_id=A2` it offers the general applications plus those dedicated to the
tenant answered in A2; without it, only the general ones. Inactive applications are not
offered, and those whose support has ended are marked.

When an application is missing, the requester describes it in the same question. The
approver sees its data in the request, and the approval of the change adds it to the table,
together with its supplier if that is new; a rejected request adds nothing. Approvers do
not need the permission to add applications: approving the change is enough. Emergency
changes add them with the retroactive approval, standard changes, approved beforehand, when
they start.

Questions that make sense only with applications, such as who looks after them, can use the
condition `B5 not empty`; `B5 = <name>` holds when that application is among the chosen ones.

**Installations** link applications and virtual machines: the application page lists its VMs,
the VM page has an "Applications" panel. They are recorded by the change: when its branch is
merged, the applications of the request are linked to the VMs it created; at the closure, to
the VMs linked by hand as created, or else to the VM to modify. For the existing VMs add them
by hand or with a bulk import (**Changes → Installations**; columns `application` and
`virtual_machine`, or `virtual_machine.id` when names are repeated). Deleting a VM removes its
installations, once the branch that deletes it is merged.

**Suppliers** have their own table only when no other plugin holds them: if
[netbox-lifecycle](https://github.com/DanSheps/netbox-lifecycle) is installed its vendors
are used, and the local table disappears from the menu. The `supplier_model` setting
chooses another table, e.g. `dcim.manufacturer`. There is no database dependency on
the other plugin; a supplier in use cannot be deleted. After installing
netbox-lifecycle or changing the setting, `manage.py move_suppliers` points the existing
applications to the new table.

### Execution data

Each question is **filled in by** the requester (default) or the executor. The request
asks what is needed (e.g. "Antivirus: yes"); the executor records how it was done (e.g.
"Antivirus product", shown only if the requester asked for one). Executor questions:

- appear in the **Execution data** panel of the change and are edited with its
  **Edit** button while the change is executing, by whoever may execute it;
- use the same types, choice lists and conditions; a condition may refer to any
  earlier question, but a requester question cannot depend on an executor question;
- can be recorded a few at a time, as the work goes on;
- block **Send to verification** while a required one (visible for the current
  answers) has no answer; checklist items can become not applicable from them;
- cannot fill change fields; they are stored with the other answers, shown read-only
  to the verifier and printed in their own section.

The REST API returns all the answers; through `answers` it accepts only the
requester's, until approval, and keeps the executor's unchanged.

### Checklist item rules; work in stages

Three independent settings of a checklist template item say how strict it is. The
defaults are those of earlier releases.

**Requirement**: must it be completed before the change goes to verification?

| Value | Meaning |
|-------|---------|
| `mandatory` (default) | done, or not applicable |
| `optional` | can be left undone |
| `disabled` | kept in the template, not copied to new changes |

**Effect on the next items** (`binding`), while the item is still open:

| Value | Items after it | How to go on |
|-------|----------------|--------------|
| `none` (default) | free; if it fails, the next phases are blocked | |
| `hard` | wait | only by doing it (or if the answers make it not applicable) |
| `soft` | wait | by doing it, or by marking it not applicable with a reason |
| `deferrable` | always free, even if it fails | it can be **deferred**, with a reason and optionally a date |

**Depends on**: codes of earlier items to complete, or of questions to answer, before this
one (e.g. `3.1, R1`). Disabled items and questions hidden by the answers do not count.

An item that waits cannot be marked done or failed; the page says what it waits for. It can
still be marked not applicable or, if deferrable, deferred. For example, when a disk is
extended, a `soft` backup item makes the extension wait, but can be skipped with the reason
"no data on the VM". When a VM is created, monitoring and backup are `deferrable`, and the
restore test depends on the backup.

A deferred item is still to be done: it does not stop the merge of the branch, but the
change cannot go to verification. So the work can be done in stages:

1. do the items that can be done now and defer the others;
2. merge the branch: NetBox matches what exists;
3. **Suspend** the change, with the reason (its checklist is frozen, its branch can still be
   merged), or leave it executing;
4. **Resume** it, create a further branch for the rest (the panel lists the ones merged
   before), complete the deferred items, merge and send to verification.

### netbox-branching

Plugin models are never branched: changes, checklists and their journal always live
in main. A change has one open branch at a time, created from the change page (named
`chg-NNNNNN-<title>`) or linked while drafting, so the approver can review the exact
changes. Then:

- the branch can be **merged only while the change is executing or suspended**, whatever
  the state of the checklist (the merge button explains why it is refused otherwise);
- once it is merged, a further branch can be added while the change is executing
  (`chg-NNNNNN-2-<title>`…);
- the change cannot be sent to verification until all its branches are merged;
- at merge, the objects created, modified or removed in the branch are linked to
  the change automatically, with a journal entry.

### VM disks from the request

A table question with the target "Disks of the VM" holds one row per disk, the first
being the system disk. Columns, by name: `gb` (size in GB), `type`, `connection`,
`mount` and `description`. While the change is executing, an executor picks the VM
(those created in the change's branch come first) and the disks are created inside
the branch as "Hard disk 1…N", with the custom fields of `virtual_disk_fields` (select
values are matched by label). Existing disks are left untouched.

### Resources of an existing VM

A template changes the resources of a VM with questions marked by their target:

| Target                 | Question type   | Meaning                                         |
|------------------------|-----------------|-------------------------------------------------|
| `virtual_machine`      | virtual machine | the VM to modify                                |
| `vcpus`                | number          | vCPUs after the change (total)                  |
| `memory_gb`            | number          | memory after the change, in GB (total)          |
| `virtual_disk_changes` | table           | one row per disk operation                      |

The disk table has the columns `action`, `disk` (a `disk` column whose `source` is the
VM question) and `gb` (size after the change), plus optionally `type`, `connection`,
`mount` and `description` as for new VMs; `"actions"` maps the labels of the action
column to `add`, `extend`, `shrink` and `remove`. See `examples/vm-resources.json`.

With `"extend_by": true` in the table, `gb` of an extend row is the **space to add**
instead of the new size, which is computed from the size at the request.

- When the VM is chosen, the form shows its current resources and offers its disks;
  the answer keeps them ("at the request"), so approver and verifier see the starting
  point even after the VM changed.
- The request is refused when it asks for what the VM already has, extends a disk to
  a smaller size, shrinks it to a larger one, names a disk twice or a disk the VM
  does not have.
- The VM is linked to the change as *involved* from the request on, and becomes
  *modified* when the branch is merged.
- While the change is executing, the **Resources of the VM** panel shows before and
  after and an executor can **Apply in the branch**: vCPUs and memory are set, disks
  resized or deleted, new disks created as the next "Hard disk N" with the custom
  fields of `virtual_disk_fields`. NetBox object permissions apply. Applying again
  changes nothing (disks added in the branches of the change are counted), so the branch can be
  reviewed and fixed by hand before the merge.

GB are converted with NetBox's `RAM_BASE_UNIT` and `DISK_BASE_UNIT` (1000 by default;
set 1024 if memory and disk sizes come from a hypervisor in MiB).

### Evidence validators

A checklist item can require its evidence to match a named pattern (host names, VLAN
names…). Validators are data: **Changes → Evidence validators** (REST
`/api/plugins/change-workflow/evidence-validators/`, GraphQL `evidence_validator_list`),
so they change without touching `configuration.py` or restarting NetBox.

- Fields: name (referred to by the items), pattern (Python regular expression; the whole
  evidence must match, surrounding blanks ignored), message, valid examples (one per line,
  each checked against the pattern on save) and description. The page of a validator lists
  the items that use it.
- Who may change them is decided by NetBox object permissions on *evidence validator*:
  `setup_workflow_permissions` grants only *view* to the workflow roles, so by default only
  superusers and whoever you give *add/change* can edit them.
- An item can only name a validator that exists (the item form offers them as a list).
- Template files may carry their validators in a `validators` section (matched by name,
  never deleted); importing such a file from the UI requires permission to add and change
  validators.
- Validators still in `PLUGINS_CONFIG` keep working and are listed on the validators page;
  to move one, create it in the UI with the same name, then remove it from the configuration.

### Rejecting, reopening and cloning a change; failed checks

**Reject** stops a change at any stage after the request (requested, approved,
executing, verifying), for every change type. The only input is the reason, in the
comment field of the Workflow panel. Who may reject:

| Stage | Who |
|-------|-----|
| Requested | approvers; for standard and emergency changes (no prior approval) also executors |
| Approved, Executing, Suspended | approvers and executors |
| Verifying | approvers and verifiers |

A rejection at the request is recorded as an approval decision; later ones are recorded
in the journal. Requester, assignee and whoever executed checklist items are notified.
A rejected change is final. Anything already done in the infrastructure or merged from
the branch is not undone: describe it in the reason, or open a new change to roll it back.

A checklist item marked **Failed** (unless optional or deferrable) blocks the following phases: their items can no longer
be updated (so the change cannot go to verification, or be closed), while the other items
of the same phase can still be done, in any order. The change page shows which item
failed. The failed item itself can still be corrected if it was marked by mistake;
otherwise reject the change. Phases follow the order of their first item in the checklist.

**Reopen** brings a rejected, closed or cancelled change back to the status it had before
becoming final (a closed change back to verification; its outcome and closure summary
move to the journal). It needs a reason and is available to verifiers and administrators
(superusers). Requester, assignee and executors are notified (approvers too, when the
change goes back to the request).

**Clone** (change page, any state) opens a new draft with the template, tenant, ticket,
assignee, urgency, impact, texts and the requester's answers of the change, to resubmit a
rejected request with the missing parts. Execution data, checklist and history are not
copied; the new change's journal names its source. It needs the requester role.

### PDF exports of a change

The **Export PDF** menu of the change produces a PDF in any state, with the status of the
change when it was exported, who exported it and when, and page numbers.

- **Request and approval**: change data, the requester's answers, description and plans,
  approvals and linked objects, with signature lines for requester and approver. For a
  paper copy to sign and file.
- **Execution worksheet**: the request and approvals, then the executor's questions and
  the checklist as fillable fields, to fill in on screen or on paper: radio buttons and
  check boxes for choices and outcomes (done, N/A, failed), text fields and table grids for
  answers and evidence, the item instructions and expected evidence, and a field for
  initials and date. Questions hidden by the request answers are left out; those that
  depend on another executor answer are marked "Only if …". Answers and items already
  recorded online are printed as recorded. For work done offline, to be copied into the
  change afterwards. Field names: `q.<code>` (as in the request form),
  `item.<code>.outcome` (`done`, `na`, `failed`), `item.<code>.evidence`,
  `item.<code>.by`, with "." in item codes replaced by "_".
- **Complete record**: everything, execution data, checklist with evidence, closure
  summary and journal included. For the archive.

### Request form (PDF)

**Request form (PDF)** on a change template page downloads a blank request form as a
fillable PDF, to fill in on screen (any PDF viewer with forms: browsers, Acrobat Reader,
Okular…) or to print and fill in by hand, e.g. when the requester cannot reach NetBox.
It holds:

- the change fields not filled by a question (ticket, urgency, impact, planned dates) plus
  requester and date;
- the requester's questions by section, with help text, "only if" conditions and `*` for
  the required ones: text fields (several lines for long text), radio buttons for a choice,
  check boxes for multiple choices, a drop-down for lists longer than 15 values (with a note
  for paper), a grid of fields for table questions (at least 3 rows, `min_rows` if more);
- the plans, with the template's default texts prefilled, and signature lines for
  requester and approver.

Executor questions are not included. The form is entered in NetBox afterwards, where the
answers are checked. Field names are stable, so a filled form can be read by a script:
`q.<code>` (radio buttons export `o1`, `o2`… in the order of the choices), `q.<code>.<n>`
for each check box, `q.<code>.<row>.<column>` for table cells and `change.<field>`.

### Bulk operations

Templates, template items, questions, choice lists and their values support NetBox's bulk
import (CSV, JSON or YAML), bulk edit and bulk delete. In imports, templates and choice lists
are referenced by name, e.g. for choice list values:

```csv
choice_list,value,comment
Operating systems,Debian 13,
Operating systems,Windows Server 2025,Datacenter edition
```

Changes cannot be imported or bulk edited: they move only through the workflow.

### Management commands

| Command | Purpose |
|---------|---------|
| `import_change_template FILE [--prune] [--dry-run]` | Create or update a template, its questions, choice lists and checklist from a JSON file. The format is documented in the command; see [examples/new-vm.json](examples/new-vm.json). The same import is available in the UI: **Changes → Change templates → Import from file**. |
| `setup_workflow_permissions [--dry-run] [--no-lookups]` | Create or update the object permissions "Change workflow – <role>" for the groups in `role_groups`. |
| `move_suppliers [--dry-run]` | Point the applications to the supplier table in use, matching the suppliers by name and creating the missing ones. |
| `cleanup_before_uninstall [--dry-run]` | Delete the notifications, subscriptions, bookmarks, journal entries, tags and permissions that point to plugin objects. Run it before `migrate netbox_change_workflow zero` when uninstalling: otherwise NetBox pages listing those records fail. |

### REST API

Endpoints under `/api/plugins/change-workflow/`: changes, checklist items, approvals,
change objects, templates, template items, questions, choice lists, choice list items,
applications, application installations and suppliers. In `answers`, an `applications` question takes a list of IDs and
`{"proposal": {"name": "…", "supplier": "…", "dedicated": "yes", "support_channel": "…",
"support_end": "YYYY-MM-DD", "update_channel": "…", "internal_contact": "…",
"description": "…"}}` for the ones to add. An application is written with the `supplier_id`
of the supplier table in use. Workflow actions on a change:

- `POST changes/{id}/transition/` `{"transition": "submit", "comment": "…"}`; transitions:
  `submit`, `approve`, `reject`, `approve_late` (emergency), `start`, `start_preauthorized`
  (standard and emergency), `suspend`, `resume`, `to_verification`, `send_back`, `close` (with `outcome` and
  `closure_summary`), `cancel`, `reopen`
- `POST changes/{id}/branch/` `{"action": "create" | "link" | "unlink", "branch": <id>}`
- `POST checklist-items/{id}/set-status/` `{"status": "done|na|failed|deferred|todo", "evidence": "…",
  "na_reason": "…", "deferred_until": "YYYY-MM-DD"}` (`na_reason` also gives the reason of a deferral)
- `POST changes/{id}/create-disks/` `{"virtual_machine": <id in the branch>}`

### GraphQL API

All plugin models are available in NetBox's GraphQL API (`/graphql/`), with filters,
subject to the user's object permissions: `change`, `change_list`, `change_template`,
`change_template_list`, `checklist_item`, `approval`, `change_object`, `choice_list`,
`template_question`, `application`, `application_installation`,
`supplier` and their `_list` variants. A change also exposes `number` and
`priority`. Example:

```graphql
{
  change_list(filters: {status: {exact: STATUS_EXECUTING}}) {
    number
    title
    priority
    tenant { name }
    checklist { code title status }
    linked_objects { object_type { model } object_id role }
  }
}
```

Workflow transitions are not available through GraphQL: use the REST API.

## Uninstalling

```shell
cd /opt/netbox/netbox
sudo /opt/netbox/venv/bin/python manage.py cleanup_before_uninstall
sudo /opt/netbox/venv/bin/python manage.py migrate netbox_change_workflow zero
```

Then remove the plugin from `PLUGINS`, `PLUGINS_CONFIG` and `local_requirements.txt`,
run `pip uninstall netbox-change-workflow` and restart NetBox. The changelog of the
plugin objects is kept.

## Translations

English is the source language. Translations ship for all the languages included in
NetBox: Chinese, Czech, Danish, Dutch, French, German, Italian, Japanese, Korean,
Latvian, Polish, Portuguese, Russian, Spanish, Turkish and Ukrainian. Corrections are
welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Development

See [CONTRIBUTING.md](CONTRIBUTING.md) for running the tests and updating the translations.

## License

Copyright 2026 Flavio Visentin. Licensed under the [Apache License 2.0](LICENSE).
