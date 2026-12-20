import os
import tempfile
import unittest
from datetime import date
from unittest.mock import patch
from uuid import uuid4

from flask import Flask
from database import get_db, init_db
from budget_month_plan_service import rows as month_plan_rows
from budget_plan_read_service import category_details
from budget_planning_service import reserve_plans
from budget_category_hierarchy_service import category_workspace
import budget_reserves_service as service


class FrozenDate(date):
    current = date(2026, 12, 14)

    @classmethod
    def today(cls):
        return cls.current


class FundingAsCostTest(unittest.TestCase):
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
            "INSERT INTO budget_categories_v2 (name) VALUES ('Ubezpieczenia')").lastrowid
        db.commit()
        FrozenDate.current = date(2026, 12, 14)
        patcher = patch('budget_reserves_service.date', FrozenDate)
        patcher.start(); self.addCleanup(patcher.stop)

    def create(self, **extra):
        data = dict(name='Ubezpieczenie mieszkania', notes='', account_id=self.account,
                    target_amount=1440, due_date='2027-12-14', frequency='YEARLY',
                    category_id=self.category, request_id=str(uuid4()))
        data.update(extra)
        return service.save(data)['id']

    def move(self, reserve_id, kind, amount, day='2026-12-14'):
        item = next(r for r in service.workspace()['items'] if r['id'] == reserve_id)
        data = dict(kind=kind, amount=amount, date=day, notes='',
                    request_id=str(uuid4()), version=item['version'])
        if kind == 'SPEND':
            data['category_id'] = self.category
        return service.move(reserve_id, data)

    def plan_rows(self, month='2026-12'):
        db = get_db()
        reserves = reserve_plans(db, month)
        categories = [dict(id=self.category, parent_id=None, planned=0, planned_bills=0, remaining=0)]
        result = month_plan_rows(db, month, categories, [], [], reserves,
                                 dict(income=0, expected_income=0))
        return {r['kind']: r for r in result}, reserves, categories

    def test_flag_off_keeps_current_behaviour(self):
        reserve = self.create()
        self.move(reserve, 'ADD', 120)
        rows, reserves, _ = self.plan_rows()
        self.assertFalse(reserves[0]['funding_counts_as_cost'])
        self.assertEqual(rows['DAILY']['done'], 0)
        self.assertEqual(rows['RESERVES']['done'], 120)

    def test_flag_on_counts_deposit_as_spent(self):
        reserve = self.create(funding_counts_as_cost=True)
        self.move(reserve, 'ADD', 120)
        rows, reserves, categories = self.plan_rows()
        self.assertTrue(reserves[0]['funding_counts_as_cost'])
        self.assertEqual(rows['DAILY']['done'], 120)
        self.assertEqual(rows['DAILY']['month_cost'], 120)
        self.assertEqual(rows['RESERVES']['done'], 0)
        details = category_details(get_db(), '2026-12', categories, [], [], reserves)
        self.assertEqual(details[self.category]['ordinary_spent'], 120)
        workspace = {c['id']: c for c in category_workspace(get_db(), '2026-12')}
        self.assertEqual(workspace[self.category]['spent'], 120)

    def test_spend_from_flagged_reserve_is_not_month_cost_again(self):
        reserve = self.create(funding_counts_as_cost=True)
        self.move(reserve, 'ADD', 120)
        FrozenDate.current = date(2027, 1, 10)
        self.move(reserve, 'SPEND', 120, day='2027-01-10')
        rows, _, _ = self.plan_rows('2027-01')
        # Payment is visible as done, but its month cost is zero: the cost
        # was already counted in the deposit month.
        self.assertEqual(rows['RESERVE_COST']['done'], 120)
        self.assertEqual(rows['RESERVE_COST']['month_cost'], 0)
        self.assertEqual(rows['DAILY']['done'], 0)
        workspace = {c['id']: c for c in category_workspace(get_db(), '2027-01')}
        self.assertEqual(workspace[self.category]['spent'], 0)

    def test_flag_does_not_change_the_remaining_plan(self):
        from budget_summary_service import monthly_budget_totals
        db = get_db()
        db.execute("INSERT INTO budget_plans_v2(category_id,month,amount_cents) "
                   "VALUES(?,'2026-12',20000)", (self.category,))
        db.commit()
        reserve = self.create(funding_counts_as_cost=True)
        self.move(reserve, 'ADD', 30)
        # Whether the deposit counts as this month's cost or as a set-aside it
        # must reduce the remaining plan exactly once, so the flag cannot change it.
        flagged = monthly_budget_totals(db, '2026-12')['remaining_commitments']
        db.execute('UPDATE budget_reserves SET funding_counts_as_cost=0 WHERE id=?', (reserve,))
        db.commit()
        plain = monthly_budget_totals(db, '2026-12')['remaining_commitments']
        self.assertEqual(flagged, plain)


if __name__ == '__main__':
    unittest.main()
