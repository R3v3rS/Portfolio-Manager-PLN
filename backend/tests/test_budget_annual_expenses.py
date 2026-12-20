import os
import tempfile
import unittest
from datetime import date
from unittest.mock import patch
from uuid import uuid4

from flask import Flask
from database import get_db, init_db
from budget_category_hierarchy_service import category_workspace
from budget_refunds_service import flows as net_flows
from budget_summary_service import monthly_budget_totals
import budget_annual_service as annual


class FrozenDate(date):
    current = date(2026, 12, 14)

    @classmethod
    def today(cls):
        return cls.current


class AnnualExpenseTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = Flask(__name__)
        self.app.config.update(TESTING=True, DATABASE=os.path.join(self.temp.name, 't.db'))
        init_db(self.app)
        self.ctx = self.app.app_context(); self.ctx.push(); self.addCleanup(self.ctx.pop)
        db = get_db()
        self.account = db.execute(
            "INSERT INTO budget_accounts (name,balance,currency) VALUES ('Konto',10000,'PLN')").lastrowid
        self.category = db.execute(
            "INSERT INTO budget_categories_v2 (name) VALUES ('Wycieczki')").lastrowid
        db.commit()
        FrozenDate.current = date(2026, 12, 14)
        patcher = patch('budget_annual_service.date', FrozenDate)
        patcher.start(); self.addCleanup(patcher.stop)

    def item(self, expense_id, year=2026):
        return next(i for i in annual.workspace(year)['items'] if i['id'] == expense_id)

    def create(self, **extra):
        data = dict(name='Ubezpieczenie auta', notes='', amount=1200, year=2026,
                    account_id=self.account, category_id=self.category, request_id=str(uuid4()))
        data.update(extra)
        return annual.save(data)['id']

    def paid_annual_ids(self):
        return {r[0] for r in get_db().execute(
            'SELECT id FROM budget_entries_v2 WHERE annual_expense_id IS NOT NULL')}

    def test_paid_annual_expense_stays_out_of_month_cost_and_plan(self):
        expense = self.create()
        item = self.item(expense)
        annual.pay(expense, dict(date='2026-12-14', request_id=str(uuid4()), version=item['version']))
        db = get_db()

        # It is recorded as a real expense entry linked to the annual item.
        entries = self.paid_annual_ids()
        self.assertEqual(len(entries), 1)
        self.assertEqual(self.item(expense)['status'], 'DONE')

        # But it neither counts as month cost nor as spending in the category plan.
        self.assertEqual(net_flows(db, '2026-12-01', '2026-12-31')[1], 0)
        self.assertEqual(monthly_budget_totals(db, '2026-12')['monthly_income_cost'], 0)
        workspace = {c['id']: c for c in category_workspace(db, '2026-12')}
        self.assertEqual(workspace[self.category]['spent'], 0)

        # The money genuinely left the account.
        self.assertEqual(db.execute('SELECT balance FROM budget_accounts WHERE id=?',
                                    (self.account,)).fetchone()[0], 8800)

    def test_pay_is_idempotent(self):
        expense = self.create()
        version = self.item(expense)['version']
        token = str(uuid4())
        first = annual.pay(expense, dict(date='2026-12-14', request_id=token, version=version))
        second = annual.pay(expense, dict(date='2026-12-14', request_id=token, version=version))
        self.assertEqual(first['entry_id'], second['entry_id'])
        self.assertEqual(len(self.paid_annual_ids()), 1)

    def test_unpay_restores_plan_and_balance(self):
        expense = self.create()
        annual.pay(expense, dict(date='2026-12-14', request_id=str(uuid4()),
                                 version=self.item(expense)['version']))
        annual.unpay(expense, dict(request_id=str(uuid4()), version=self.item(expense)['version']))
        db = get_db()
        self.assertEqual(self.item(expense)['status'], 'PLANNED')
        self.assertEqual(len(self.paid_annual_ids()), 0)
        self.assertEqual(db.execute('SELECT balance FROM budget_accounts WHERE id=?',
                                    (self.account,)).fetchone()[0], 8800 + 1200)

    def test_workspace_reports_annual_limit(self):
        self.create()
        self.create(name='Wakacje', amount=3000)
        totals = annual.workspace(2026)['totals']
        self.assertEqual(totals['planned'], 4200)
        self.assertEqual(totals['remaining'], 4200)
        self.assertEqual(totals['count'], 2)


if __name__ == '__main__':
    unittest.main()
