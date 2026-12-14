from odoo import api, fields, models
from odoo.exceptions import UserError, ValidationError
from odoo.tools.misc import format_date


class HfBankReconciliation(models.Model):
    """Statement-match reconciliation: tick off what cleared the bank.

    The list holds the journal's uncleared items up to the statement date:
    payments still on Outstanding Payments / Receipts, and entries posted
    straight to the bank (or card) account. Finishing needs a zero
    difference. It turns each ticked payment into a bank statement line
    matched with the payment, so the payment and its bills become Paid, and
    marks the ticked direct entries as cleared.
    """

    _name = "hf.bank.reconciliation"
    _description = "Bank Reconciliation"
    _inherit = ["mail.thread", "mail.activity.mixin"]
    _order = "statement_date desc, id desc"
    _check_company_auto = True

    journal_id = fields.Many2one(
        "account.journal",
        string="Bank Account",
        required=True,
        check_company=True,
        domain=[("type", "=", "bank")],
        tracking=True,
        help="The bank or credit card journal being reconciled.",
    )
    statement_date = fields.Date(
        required=True,
        tracking=True,
        help="The ending date on the bank statement.",
    )
    statement_balance = fields.Monetary(
        string="Statement Ending Balance",
        currency_field="currency_id",
        tracking=True,
        help="For a credit card, the amount owed on the statement.",
    )
    state = fields.Selection(
        [("draft", "In Progress"), ("done", "Reconciled")],
        string="Status",
        default="draft",
        required=True,
        readonly=True,
        copy=False,
        tracking=True,
    )
    company_id = fields.Many2one(
        "res.company",
        required=True,
        default=lambda self: self.env.company,
    )
    currency_id = fields.Many2one(
        related="company_id.currency_id",
    )
    is_card = fields.Boolean(
        string="Credit Card",
        compute="_compute_is_card",
        help="The journal's account is a credit card liability: balances are amounts owed.",
    )
    previous_id = fields.Many2one(
        "hf.bank.reconciliation",
        string="Previous Reconciliation",
        compute="_compute_previous_id",
    )
    beginning_balance = fields.Monetary(
        compute="_compute_previous_id",
        currency_field="currency_id",
        help="The ending balance of the previous reconciliation (zero for the first one).",
    )
    line_ids = fields.One2many(
        "account.move.line",
        "hf_bank_rec_id",
        string="Transactions",
    )
    statement_line_ids = fields.One2many(
        "account.bank.statement.line",
        "hf_bank_rec_id",
        string="Statement Lines",
        help="Created when finishing, one per cleared payment, matched with that payment.",
    )
    cleared_deposits = fields.Monetary(
        compute="_compute_totals",
        currency_field="currency_id",
        help="Cleared money in: deposits, or payments to the card.",
    )
    cleared_payments = fields.Monetary(
        compute="_compute_totals",
        currency_field="currency_id",
        help="Cleared money out: checks and payments, or card charges.",
    )
    cleared_balance = fields.Monetary(
        compute="_compute_totals",
        currency_field="currency_id",
        help="Beginning balance plus or minus the cleared items.",
    )
    difference = fields.Monetary(
        compute="_compute_totals",
        currency_field="currency_id",
        help="Statement ending balance minus cleared balance. Must be zero to finish.",
    )
    statement_file = fields.Binary(
        string="Statement",
        attachment=True,
        copy=False,
    )
    statement_filename = fields.Char()
    note = fields.Text()

    @api.depends("journal_id", "statement_date")
    def _compute_display_name(self):
        for rec in self:
            if rec.journal_id and rec.statement_date:
                rec.display_name = f"{rec.journal_id.name} · {format_date(self.env, rec.statement_date)}"
            else:
                rec.display_name = self.env._("New Reconciliation")

    @api.depends("journal_id.default_account_id.account_type")
    def _compute_is_card(self):
        for rec in self:
            rec.is_card = rec.journal_id.default_account_id.account_type == "liability_credit_card"

    @api.depends("journal_id", "statement_date")
    def _compute_previous_id(self):
        for rec in self:
            previous = self.browse()
            if rec.journal_id and rec.statement_date:
                previous = self.search([
                    ("journal_id", "=", rec.journal_id.id),
                    ("state", "=", "done"),
                    ("statement_date", "<", rec.statement_date),
                    ("id", "!=", rec._origin.id or 0),
                ], order="statement_date desc, id desc", limit=1)
            rec.previous_id = previous
            rec.beginning_balance = previous.statement_balance

    @api.depends("beginning_balance", "statement_balance", "is_card",
                 "line_ids.hf_rec_cleared", "line_ids.debit", "line_ids.credit")
    def _compute_totals(self):
        for rec in self:
            cleared = rec.line_ids.filtered("hf_rec_cleared")
            rec.cleared_deposits = sum(cleared.mapped("debit"))
            rec.cleared_payments = sum(cleared.mapped("credit"))
            change = rec.cleared_deposits - rec.cleared_payments
            rec.cleared_balance = rec.beginning_balance + (-change if rec.is_card else change)
            rec.difference = rec.currency_id.round(rec.statement_balance - rec.cleared_balance)

    @api.constrains("journal_id", "state")
    def _check_one_in_progress(self):
        for rec in self.filtered(lambda r: r.state == "draft"):
            if self.search_count([
                ("journal_id", "=", rec.journal_id.id),
                ("state", "=", "draft"),
                ("id", "!=", rec.id),
            ], limit=1):
                raise ValidationError(self.env._(
                    "%s already has a reconciliation in progress. Finish or delete it first.",
                    rec.journal_id.display_name,
                ))

    @api.constrains("journal_id")
    def _check_journal_currency(self):
        for rec in self:
            if rec.journal_id.currency_id and rec.journal_id.currency_id != rec.company_id.currency_id:
                raise ValidationError(self.env._(
                    "%s is in a foreign currency. Reconcile it with Accounting > Reconcile instead.",
                    rec.journal_id.display_name,
                ))

    @api.constrains("journal_id", "statement_date")
    def _check_statement_date(self):
        for rec in self:
            later = self.search([
                ("journal_id", "=", rec.journal_id.id),
                ("state", "=", "done"),
                ("statement_date", ">=", rec.statement_date),
                ("id", "!=", rec.id),
            ], limit=1)
            if later:
                raise ValidationError(self.env._(
                    "The statement date must be after the last reconciliation (%s).",
                    later.display_name,
                ))

    # -------------------------------------------------------------------------
    # CRUD
    # -------------------------------------------------------------------------

    @api.model_create_multi
    def create(self, vals_list):
        recs = super().create(vals_list)
        recs.action_refresh()
        return recs

    def write(self, vals):
        if vals.keys() & {"journal_id", "statement_date", "statement_balance"}:
            if any(rec.state == "done" for rec in self):
                raise UserError(self.env._("Reopen the reconciliation before changing it."))
        res = super().write(vals)
        if vals.keys() & {"journal_id", "statement_date"}:
            self.action_refresh()
        return res

    @api.ondelete(at_uninstall=False)
    def _unlink_only_in_progress(self):
        if any(rec.state == "done" for rec in self):
            raise UserError(self.env._("Reopen the reconciliation before deleting it."))

    def unlink(self):
        self.line_ids.write({"hf_bank_rec_id": False, "hf_rec_cleared": False})
        return super().unlink()

    # -------------------------------------------------------------------------
    # Candidate lines
    # -------------------------------------------------------------------------

    def _outstanding_accounts(self):
        """Accounts the journal's payments wait on until the bank clears them."""
        self.ensure_one()
        journal = self.journal_id
        method_lines = journal.inbound_payment_method_line_ids | journal.outbound_payment_method_line_ids
        accounts = method_lines.payment_account_id
        chart = self.env["account.chart.template"].with_context(
            allowed_company_ids=self.company_id.root_id.ids,
        )
        for ref in ("account_journal_payment_debit_account_id", "account_journal_payment_credit_account_id"):
            accounts |= chart.ref(ref, raise_if_not_found=False) or self.env["account.account"]
        return accounts.filtered("reconcile") - journal.default_account_id

    def _candidate_line_domain(self):
        self.ensure_one()
        bank_account = self.journal_id.default_account_id
        return [
            ("company_id", "=", self.company_id.id),
            ("parent_state", "=", "posted"),
            ("date", "<=", self.statement_date),
            ("hf_bank_rec_id", "=", False),
            ("display_type", "not in", ("line_section", "line_note")),
            "|",
            # Entries posted straight to the bank account, except the
            # statement lines this screen created for cleared payments.
            "&", ("account_id", "=", bank_account.id),
            "|", ("statement_line_id", "=", False), ("statement_line_id.hf_bank_rec_id", "=", False),
            # Payments still waiting on an outstanding account.
            "&", "&", ("journal_id", "=", self.journal_id.id),
            ("account_id", "in", self._outstanding_accounts().ids),
            ("reconciled", "=", False),
        ]

    # -------------------------------------------------------------------------
    # Actions
    # -------------------------------------------------------------------------

    def action_refresh(self):
        """Load uncleared posted items up to the statement date, and drop
        ones that no longer belong (later date, reset to draft, matched
        elsewhere)."""
        Line = self.env["account.move.line"]
        for rec in self.filtered(lambda r: r.state == "draft"):
            stale = rec.line_ids.filtered(lambda line: (
                line.date > rec.statement_date
                or line.parent_state != "posted"
                or (line.account_id != rec.journal_id.default_account_id and line.reconciled)
                or (line.account_id != rec.journal_id.default_account_id and line.journal_id != rec.journal_id)
            ))
            stale.write({"hf_bank_rec_id": False, "hf_rec_cleared": False})
            Line.search(rec._candidate_line_domain()).write({"hf_bank_rec_id": rec.id})
        return True

    def action_clear_all(self):
        self.filtered(lambda r: r.state == "draft").line_ids.write({"hf_rec_cleared": True})
        return True

    def action_finish(self):
        for rec in self:
            if rec.state != "draft":
                continue
            if not rec.currency_id.is_zero(rec.difference):
                raise UserError(self.env._(
                    "The difference must be zero to finish. It is %(difference)s.",
                    difference=rec.difference,
                ))
            rec.line_ids.filtered(lambda line: not line.hf_rec_cleared).write({"hf_bank_rec_id": False})
            payment_lines = rec.line_ids.filtered(
                lambda line: line.account_id != rec.journal_id.default_account_id
            )
            rec._match_payment_lines(payment_lines)
            rec.state = "done"
        return True

    def _match_payment_lines(self, lines):
        """Clear each payment line through a statement line on the
        statement date, matched with it, as a bank import would."""
        self.ensure_one()
        if not lines:
            return
        if lines.filtered(lambda line: line.reconciled):
            raise UserError(self.env._(
                "Some payments were matched elsewhere since you loaded them. Click Refresh."
            ))
        st_lines = self.env["account.bank.statement.line"].create([{
            "journal_id": self.journal_id.id,
            "date": self.statement_date,
            "amount": line.balance,
            "partner_id": line.partner_id.id,
            "payment_ref": " ".join(filter(None, [line.move_id.name, line.move_id.ref])),
            "counterpart_account_id": line.account_id.id,
            "hf_bank_rec_id": self.id,
        } for line in lines])
        for st_line, line in zip(st_lines, lines):
            counterpart = st_line.move_id.line_ids.filtered(lambda l: l.account_id == line.account_id)
            (counterpart | line).reconcile()

    def action_reopen(self):
        for rec in self:
            if rec.state != "done":
                continue
            later = self.search([
                ("journal_id", "=", rec.journal_id.id),
                ("state", "=", "done"),
                ("statement_date", ">", rec.statement_date),
            ], limit=1)
            if later:
                raise UserError(self.env._(
                    "Only the most recent reconciliation can be reopened. Reopen %s first.",
                    later.display_name,
                ))
            rec.state = "draft"
            st_lines = rec.statement_line_ids
            st_lines.line_ids.remove_move_reconcile()
            st_lines.unlink()
            rec.action_refresh()
        return True
