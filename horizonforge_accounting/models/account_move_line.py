from odoo import api, fields, models
from odoo.exceptions import UserError


class AccountMoveLine(models.Model):
    _inherit = "account.move.line"

    hf_bank_rec_id = fields.Many2one(
        "hf.bank.reconciliation",
        string="Bank Reconciliation",
        copy=False,
        index="btree_not_null",
        readonly=True,
        help="The bank reconciliation this item is listed on, or cleared in.",
    )
    hf_rec_cleared = fields.Boolean(
        string="Cleared",
        copy=False,
        help="Ticked on the bank reconciliation: the item is on the bank statement.",
    )
    hf_check_number = fields.Char(
        string="Check No.",
        related="move_id.origin_payment_id.check_number",
    )

    def action_hf_open_move(self):
        self.ensure_one()
        payment = self.move_id.origin_payment_id
        record = payment or self.move_id
        return {
            "type": "ir.actions.act_window",
            "res_model": record._name,
            "res_id": record.id,
            "view_mode": "form",
            "target": "current",
        }


class AccountBankStatementLine(models.Model):
    _inherit = "account.bank.statement.line"

    hf_bank_rec_id = fields.Many2one(
        "hf.bank.reconciliation",
        string="Bank Reconciliation",
        copy=False,
        index="btree_not_null",
        readonly=True,
        help="The bank reconciliation that created this line for a cleared payment.",
    )

    @api.ondelete(at_uninstall=False)
    def _hf_unlink_except_reconciled(self):
        if self.filtered(lambda st: st.hf_bank_rec_id.state == "done"):
            raise UserError(self.env._(
                "This statement line belongs to a finished bank reconciliation. Reopen the "
                "reconciliation instead."
            ))


class AccountMove(models.Model):
    _inherit = "account.move"

    def button_draft(self):
        done = self.line_ids.filtered(lambda line: line.hf_rec_cleared and line.hf_bank_rec_id.state == "done")
        done |= self.statement_line_id.filtered(lambda st: st.hf_bank_rec_id.state == "done").line_ids
        if done:
            raise UserError(self.env._(
                "%(entries)s cleared in the bank reconciliation %(rec)s. Reopen that "
                "reconciliation before changing it.",
                entries=", ".join(done.move_id.mapped("display_name")),
                rec=done.hf_bank_rec_id[:1].display_name or done.statement_line_id.hf_bank_rec_id[:1].display_name,
            ))
        return super().button_draft()
