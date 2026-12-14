# Deploying to production

How to set up and update the production server (`hf-erp`, Debian 13) for the
business modules:

- `horizonforge_ce_custom`
- `horizonforge_accounting`
- `horizonforge_project_custom`
- `horizonforge_job_accounting` (installs itself once the two above are installed)

The school modules, `nonprofit_accounting` and `ozark_timecard` are not installed on
this server. They are in the repository, so they show in Apps; leave them uninstalled.

## Layout

| What | Where |
|---|---|
| Odoo 19 Community source | `/opt/odoo/odoo` |
| Python venv | `/opt/odoo/venv` |
| Config | `/etc/odoo/odoo.conf` (`data_dir = /opt/odoo/data`) |
| Service | `odoo.service` (logs to the journal: `journalctl -u odoo`) |
| Database | `horizonforge` |
| This repository (branch `main`) | `/opt/odoo/horizonforge-addons` |
| OCA repositories (branch `19.0`) | `/opt/odoo/oca/<repo>` |

Everything under `/opt/odoo` belongs to the `odoo` user; run git and `odoo-bin` as
that user.

## 1. OCA repositories

Only these seven are needed, all from the official OCA GitHub, branch 19.0. Every module
the four modules need is merged there: no migration branches or forks.

```bash
sudo -u odoo mkdir -p /opt/odoo/oca
for repo in server-ux reporting-engine account-financial-tools \
            account-financial-reporting mis-builder account-reconcile \
            bank-statement-import; do
    sudo -u odoo git clone --branch 19.0 --single-branch \
        https://github.com/OCA/$repo.git /opt/odoo/oca/$repo
done
```

What each repo provides:

| Repo | Modules used |
|---|---|
| `server-ux` | `date_range` |
| `reporting-engine` | `report_xlsx`, `report_xlsx_helper` |
| `account-financial-tools` | `account_usability`, `account_fiscal_year`, `account_lock_date_update`, `account_asset_management`, `account_move_template` |
| `account-financial-reporting` | `account_financial_report`, `partner_statement`, `mis_builder_cash_flow` |
| `mis-builder` | `mis_builder`, `mis_builder_budget` |
| `account-reconcile` | `account_reconcile_oca`, `account_in_payment`, `account_statement_base` |
| `bank-statement-import` | `account_statement_import_base`, `account_statement_import_file`, `account_statement_import_file_reconcile_oca`, `account_statement_import_sheet_file`, `account_statement_import_sheet_file_xlsx` |

## 2. Config

In `/etc/odoo/odoo.conf`, under `[options]`:

```ini
addons_path = /opt/odoo/odoo/addons,/opt/odoo/horizonforge-addons,/opt/odoo/oca/server-ux,/opt/odoo/oca/reporting-engine,/opt/odoo/oca/account-financial-tools,/opt/odoo/oca/account-financial-reporting,/opt/odoo/oca/mis-builder,/opt/odoo/oca/account-reconcile,/opt/odoo/oca/bank-statement-import
```

## 3. Python packages

The venv needs Odoo's own `requirements.txt`, which already covers `openpyxl`,
`xlsxwriter`, `xlrd`, `python-dateutil` and `chardet`. The one extra package is for
`account_usability`:

```bash
sudo -u odoo /opt/odoo/venv/bin/pip install openupgradelib
```

## 4. First install

`horizonforge_accounting` sets up its starter accounts, journals, reconcile models,
fiscal year and check layout from its `_hf_accounting_post_init` hook, and that hook only
acts on companies that already have a chart of accounts (`chart_template` set). So
Invoicing, with the US chart, must be installed first.

In the web interface, as the administrator:

1. Create the database without demo data.
2. **Settings > Users & Companies > Companies**: fill in the company: name, address, **country United
   States**, phone, email, tax ID, logo. The country decides the chart, so set it first.
3. **Apps**: install **Invoicing** (`account`).
4. **Settings > Invoicing > Fiscal Localization** should show the United States
   chart (`us`), and the currency should be USD. If it shows anything else, stop
   and fix it: the chart can't be changed once there are entries.

Then from the shell, with the service stopped:

```bash
DB=horizonforge
cd /opt/odoo
sudo systemctl stop odoo
sudo -u odoo /opt/odoo/venv/bin/python /opt/odoo/odoo/odoo-bin -c /etc/odoo/odoo.conf \
    -d $DB -i horizonforge_ce_custom,horizonforge_accounting,horizonforge_project_custom \
    --stop-after-init
sudo systemctl start odoo
```

`horizonforge_job_accounting` installs itself with the other two. Check under Apps that
all four show as installed.

After installing, in the web interface:

- **Accounting > Configuration > Journals**: rename the chart's `Bank` journal to the
  checking account's name, and enter the bank account numbers on Checking, Savings and
  Credit Card.
- **Settings > Invoicing**: check the check layout (QuickBooks Voucher Check) and the
  check margins with a test print on real stock.
- If the fiscal year doesn't run January to December, correct the fiscal year under
  **Accounting > Configuration > Accounting > Fiscal Years**.

## 5. Updating

Back up first, then pull and upgrade with the service stopped:

```bash
DB=horizonforge
STAMP=$(date +%F-%H%M)
cd /opt/odoo
sudo -u odoo mkdir -p /opt/odoo/backups
sudo -u odoo pg_dump -Fc $DB -f /opt/odoo/backups/$DB-$STAMP.dump
sudo -u odoo tar czf /opt/odoo/backups/$DB-$STAMP-filestore.tgz \
    -C /opt/odoo/data/filestore $DB

sudo -u odoo git -C /opt/odoo/horizonforge-addons pull --ff-only
for repo in /opt/odoo/oca/*/; do sudo -u odoo git -C "$repo" pull --ff-only; done

sudo systemctl stop odoo
sudo -u odoo /opt/odoo/venv/bin/python /opt/odoo/odoo/odoo-bin -c /etc/odoo/odoo.conf \
    -d $DB -u horizonforge_ce_custom,horizonforge_accounting,horizonforge_project_custom,horizonforge_job_accounting \
    --stop-after-init
sudo systemctl start odoo
```

`-u` upgrades the named modules and the modules that depend on them, not their
dependencies. When the OCA pull brought changes, upgrade the OCA modules too, by adding
them to the `-u` list:

```text
date_range,report_xlsx,report_xlsx_helper,account_usability,account_fiscal_year,account_lock_date_update,account_asset_management,account_move_template,account_financial_report,partner_statement,mis_builder_cash_flow,mis_builder,mis_builder_budget,account_reconcile_oca,account_in_payment,account_statement_base,account_statement_import_base,account_statement_import_file,account_statement_import_file_reconcile_oca,account_statement_import_sheet_file,account_statement_import_sheet_file_xlsx
```

Read the upgrade output for `ERROR` or `CRITICAL` lines before starting the service. To
roll back, restore the database and filestore from the backup, and
`git -C <repo> reset --hard <previous commit>` each repository that moved.

The filestore path matches `data_dir = /opt/odoo/data` in `/etc/odoo/odoo.conf`. Run the
commands from a folder the `odoo` user can read (hence `cd /opt/odoo`); otherwise Odoo
logs harmless "Permission denied: 'html4css1.css'" warnings while rendering module
descriptions.
