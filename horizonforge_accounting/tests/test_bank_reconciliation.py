import json
from datetime import date

from odoo import Command
from odoo.exceptions import UserError, ValidationError
from odoo.tests import Form, tagged

from odoo.addons.account.tests.common import AccountTestInvoicingCommon


@tagged("post_install", "-at_install")
class TestBankReconciliation(AccountTestInvoicingCommon):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        # account_in_payment answers Paid in tests unless asked for its real state.
        cls.env = cls.env(context=dict(cls.env.context, test_get_invoice_in_payment_state=True))
        cls.bank = cls.company_data["default_journal_bank"]
        cls.Rec = cls.env["hf.bank.reconciliation"]

    def _pay(self, move_type, amount, day, journal=None):
        doc = self.init_invoice(move_type, amounts=[amount], invoice_date=date(2026, 1, day), post=True)
        self.env["account.payment.register"].with_context(
            active_model="account.move", active_ids=doc.ids,
        ).create({
            "journal_id": (journal or self.bank).id,
            "payment_date": date(2026, 1, day),
        })._create_payments()
        doc.invalidate_recordset(["payment_state"])
        return doc

    def _direct_entry(self, amount, day, journal=None):
        """An entry posted straight to the bank account (a deposit if positive)."""
        account = (journal or self.bank).default_account_id
        other = self.company_data["default_account_revenue"]
        move = self.env["account.move"].create({
            "move_type": "entry",
            "date": date(2026, 1, day),
            "journal_id": self.company_data["default_journal_misc"].id,
            "line_ids": [
                Command.create({"account_id": account.id, "debit": max(amount, 0), "credit": max(-amount, 0)}),
                Command.create({"account_id": other.id, "debit": max(-amount, 0), "credit": max(amount, 0)}),
            ],
        })
        move.action_post()
        return move

    def _rec(self, balance, day=31, month=1, journal=None):
        return self.Rec.create({
            "journal_id": (journal or self.bank).id,
            "statement_date": date(2026, month, day),
            "statement_balance": balance,
        })

    def test_finish_clears_payments(self):
        bill = self._pay("in_invoice", 100.0, 5)
        invoice = self._pay("out_invoice", 250.0, 8)
        direct = self._direct_entry(40.0, 10)
        self.assertEqual((bill.payment_state, invoice.payment_state), ("in_payment", "in_payment"))
        self._pay("in_invoice", 30.0, 15).invalidate_recordset()
        self._direct_entry(500.0, 20).button_draft()  # drafts are left out

        rec = self._rec(190.0)
        self.assertEqual(len(rec.line_ids), 4)
        self.assertEqual(rec.beginning_balance, 0.0)
        # The $30 check hasn't cleared: everything else has.
        cleared = rec.line_ids.filtered(lambda l: l.credit != 30.0)
        cleared.hf_rec_cleared = True
        self.assertEqual((rec.cleared_deposits, rec.cleared_payments, rec.difference), (290.0, 100.0, 0.0))
        rec.action_finish()

        self.assertEqual(rec.state, "done")
        self.assertEqual(rec.line_ids, cleared)
        self.assertEqual(len(rec.statement_line_ids), 2)
        self.assertTrue(all(rec.statement_line_ids.mapped("is_reconciled")))
        self.assertEqual(set(rec.statement_line_ids.mapped("date")), {date(2026, 1, 31)})
        (bill | invoice).invalidate_recordset(["payment_state"])
        self.assertEqual((bill.payment_state, invoice.payment_state), ("paid", "paid"))
        self.assertTrue(direct.line_ids.filtered("hf_rec_cleared"))
        bank_lines = self.env["account.move.line"].search([
            ("account_id", "=", self.bank.default_account_id.id), ("parent_state", "=", "posted"),
        ])
        self.assertAlmostEqual(sum(bank_lines.mapped("balance")), 190.0)

        # The uncleared check carries over to the next statement.
        nxt = self._rec(160.0, day=28, month=2)
        self.assertEqual(nxt.previous_id, rec)
        self.assertEqual(nxt.beginning_balance, 190.0)
        self.assertEqual(nxt.line_ids.mapped("credit"), [30.0])
        nxt.action_clear_all()
        nxt.action_finish()
        self.assertEqual(nxt.state, "done")

    def test_difference_must_be_zero(self):
        self._pay("in_invoice", 100.0, 5)
        rec = self._rec(-90.0)
        rec.action_clear_all()
        self.assertEqual(rec.difference, 10.0)
        with self.assertRaises(UserError):
            rec.action_finish()
        self.assertEqual(rec.state, "draft")

    def test_reopen(self):
        bill = self._pay("in_invoice", 100.0, 5)
        rec = self._rec(-100.0)
        rec.action_clear_all()
        rec.action_finish()
        payment_move = rec.line_ids.move_id
        with self.assertRaises(UserError):
            payment_move.button_draft()
        with self.assertRaises(UserError):
            rec.statement_line_ids.unlink()
        with self.assertRaises(UserError):
            rec.statement_balance = 5.0
        with self.assertRaises(UserError):
            rec.unlink()

        later = self._rec(-100.0, day=28, month=2)
        later.action_finish()
        with self.assertRaises(UserError):
            rec.action_reopen()
        later.action_reopen()
        later.unlink()

        rec.action_reopen()
        self.assertEqual(rec.state, "draft")
        self.assertFalse(rec.statement_line_ids)
        self.assertTrue(rec.line_ids.hf_rec_cleared)
        bill.invalidate_recordset(["payment_state"])
        self.assertEqual(bill.payment_state, "in_payment")
        rec.action_finish()
        bill.invalidate_recordset(["payment_state"])
        self.assertEqual(bill.payment_state, "paid")

    def test_one_in_progress_and_date_order(self):
        self._rec(0.0)
        with self.assertRaises(ValidationError):
            self._rec(0.0, day=28, month=2)

        other = self.bank.copy({"name": "Savings Test", "code": "SVT"})
        first = self._rec(0.0, journal=other)
        first.action_finish()
        with self.assertRaises(ValidationError):
            self._rec(0.0, day=15, journal=other)

    def test_refresh(self):
        rec = self._rec(0.0)
        self.assertFalse(rec.line_ids)
        self._pay("in_invoice", 100.0, 5)
        late = self._direct_entry(70.0, 31)
        rec.action_refresh()
        self.assertEqual(len(rec.line_ids), 2)
        rec.statement_date = date(2026, 1, 30)
        self.assertEqual(rec.line_ids.mapped("credit"), [100.0])
        self.assertFalse(late.line_ids.hf_bank_rec_id)

    def test_credit_card(self):
        card_account = self.env["account.account"].create({
            "name": "Test Card",
            "code": "209900",
            "account_type": "liability_credit_card",
        })
        card = self.env["account.journal"].create({
            "name": "Test Card",
            "code": "TCRD",
            "type": "bank",
            "default_account_id": card_account.id,
        })
        bill = self._pay("in_invoice", 60.0, 5, journal=card)
        rec = self._rec(60.0, journal=card)
        self.assertTrue(rec.is_card)
        rec.action_clear_all()
        self.assertEqual((rec.cleared_payments, rec.cleared_balance, rec.difference), (60.0, 60.0, 0.0))
        rec.action_finish()
        bill.invalidate_recordset(["payment_state"])
        self.assertEqual(bill.payment_state, "paid")
        self.assertAlmostEqual(card_account.current_balance, -60.0)

    def test_dashboard_and_form(self):
        def status():
            self.bank.invalidate_recordset(["kanban_dashboard"])
            return json.loads(self.bank.kanban_dashboard)["hf_rec"]

        self.assertEqual(status(), {"through": False, "in_progress": False})
        action = self.bank.action_hf_reconcile()
        with Form(self.Rec.with_context(action["context"])) as form:
            form.statement_date = date(2026, 1, 31)
        rec = form.record
        self.assertEqual(rec.journal_id, self.bank)
        self.assertTrue(status()["in_progress"])
        self.assertEqual(self.bank.action_hf_reconcile()["res_id"], rec.id)
        rec.action_finish()
        self.assertEqual(status(), {"through": "01/31/2026", "in_progress": False})
