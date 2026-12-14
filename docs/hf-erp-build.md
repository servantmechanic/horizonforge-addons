# hf-erp build record

What's installed on the production server `hf-erp`, and how it got there. The setup steps
are in [DEPLOY.md](../DEPLOY.md); this file records the build itself. SSH access details
are kept outside this public repository.

## Server

| Item | Value |
|---|---|
| OS | Debian 13 |
| Python | 3.13.5 (venv `/opt/odoo/venv`) |
| Odoo | 19.0 Community, `/opt/odoo/odoo` at `fd2d3ff0` (2026-12-12) |
| Database | `horizonforge`, company Horizon Forge (US, chart `us`, USD) |
| Config | `/etc/odoo/odoo.conf`, `data_dir = /opt/odoo/data`, 4 workers, behind a proxy on 127.0.0.1:8069 |
| Logs | `journalctl -u odoo` |
| Backups | `/opt/odoo/backups/` |

## Code (2026-12-14)

| Repository | Branch | Commit |
|---|---|---|
| `horizonforge-addons` | `main` | `8468647` |
| OCA `server-ux` | 19.0 | `25dd961` |
| OCA `reporting-engine` | 19.0 | `8f62a3d` |
| OCA `account-financial-tools` | 19.0 | `69203ce6` |
| OCA `account-financial-reporting` | 19.0 | `7b2a322` |
| OCA `mis-builder` | 19.0 | `e8e7e92` |
| OCA `account-reconcile` | 19.0 | `3878aff` |
| OCA `bank-statement-import` | 19.0 | `8ca73b3` |

Extra Python package: `openupgradelib`.

## Modules

| Module | Version |
|---|---|
| `horizonforge_ce_custom` | 19.0.1.3.0 |
| `horizonforge_project_custom` | 19.0.1.3.0 |
| `horizonforge_accounting` | 19.0.0.9.0 |
| `horizonforge_job_accounting` | 19.0.0.1.0 (installed itself) |

They come with 21 OCA modules (listed in DEPLOY.md) and core Invoicing, Sales, Project,
Timesheets, Inventory and Employees.

## History

- **2026-12-12**: server built; Odoo, Invoicing with the US chart, `horizonforge_ce_custom`
  and `horizonforge_project_custom` installed.
- **2026-12-14**: the `horizonforge_accounting` install failed with "depends on module
  account_in_payment": only `account-reconcile` was cloned, `addons_path` had no OCA
  repos, and `openupgradelib` was missing. Fixed by cloning the other six repos, setting
  `addons_path` from DEPLOY.md and installing `openupgradelib`. Then the database and
  filestore were backed up (`horizonforge-2026-12-14-1740.*`), the config was backed up
  (`/etc/odoo/odoo.conf.bak-2026-12-14-1740`), and `-i horizonforge_accounting` ran
  cleanly. Setup added the starter accounts, the Savings (`SAV`), Credit Card (`CARD`)
  and Petty Cash (`CSH1`) journals, fiscal year 2026 and the QuickBooks voucher check
  layout.

## Still to do in the UI

- Rename the `Bank` journal (`BNK1`) to the checking account's name.
- Enter the account numbers on the bank, Savings and Credit Card journals.
- Do a test check print on real stock to confirm the positions.
