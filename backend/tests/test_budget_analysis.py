"""Analysis screen numbers come from the one month-cost ledger."""
import os
import tempfile
import unittest

from flask import Flask
from database import get_db, init_db
import budget_analysis_service as analysis


class BudgetAnalysisTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.app = Flask(__name__)
        self.app.config.update(TESTING=True,
                               DATABASE=os.path.join(self.temp.name, 't.db'))
        init_db(self.app)
        self.ctx = self.app.app_context(); self.ctx.push()
        self.addCleanup(self.ctx.pop)
        db = get_db()
        self.account = db.execute(
            "INSERT INTO budget_accounts (name,balance,currency) "
            "VALUES ('Konto',10000,'PLN')").lastrowid
        self.food = db.execute(
            "INSERT INTO budget_categories_v2 (name) VALUES ('Jedzenie')").lastrowid
        self.fun = db.execute(
            "INSERT INTO budget_categories_v2 (name) VALUES ('Przyjemności')").lastrowid
        db.commit()

    def entry(self, kind, amount, day, category=None, annual_id=None):
        db = get_db()
        entry_id = db.execute(
            'INSERT INTO budget_entries_v2 (account_id,kind,amount_cents,date,'
            'description,annual_expense_id) VALUES (?,?,?,?,?,?)',
            (self.account, kind, round(amount * 100), day, 'wpis', annual_id)).lastrowid
        if category:
            db.execute('INSERT INTO budget_entry_lines_v2 (entry_id,category_id,'
                       'amount_cents) VALUES (?,?,?)',
                       (entry_id, category, round(amount * 100)))
        db.commit()
        return entry_id

    def seed_quarter(self):
        # Oct-Dec 2026: income 8000 each month, food 1000/1100/1300,
        # a 120 reserve deposit in December and a 998 annual hotel payment.
        for month, food in (('2026-10', 1000), ('2026-11', 1100), ('2026-12', 1300)):
            self.entry('INCOME', 8000, month + '-05')
            self.entry('EXPENSE', food, month + '-10', self.food)
        db = get_db()
        reserve = db.execute(
            'INSERT INTO budget_reserves (name,account_id,category_id,target_cents,'
            'start_date,due_date,anniversary,frequency,request_id,request_payload,'
            'created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)',
            ('Ubezpieczenie', self.account, self.fun, 60000, '2026-10-01',
             '2027-02-20', '2027-02-20', 'ONCE', 'r1', '{}', '2026-10-01', '2026-10-01')).lastrowid
        db.execute(
            'INSERT INTO budget_reserve_movements (reserve_id,account_id,cycle,kind,'
            'amount_cents,date,budget_cost_cents,request_id,request_payload,created_at) '
            'VALUES (?,?,?,?,?,?,?,?,?,?)',
            (reserve, self.account, 0, 'ADD', 12000, '2026-12-14', 12000,
             'm1', '{}', '2026-12-14'))
        annual_id = db.execute(
            'INSERT INTO budget_annual_expenses (name,year,planned_cents,account_id,'
            "status,request_id,request_payload,created_at,updated_at) "
            "VALUES ('Hotel',2026,99800,?,'DONE','a1','{}','2026-12-15','2026-12-15')",
            (self.account,)).lastrowid
        db.commit()
        self.entry('EXPENSE', 998, '2026-12-15', self.fun, annual_id=annual_id)
        db.execute('INSERT INTO budget_plans_v2 VALUES (?,?,?)',
                   (self.food, '2026-12', 120000))
        db.commit()

    def test_quarter_series_waterfall_and_categories(self):
        self.seed_quarter()
        result = analysis.analysis('quarter', '2026-12')
        self.assertEqual(result['months'], ['2026-10', '2026-11', '2026-12'])
        december = result['series'][-1]
        self.assertEqual(december['income'], 8000)
        self.assertEqual(december['cash_spent'], 1300)
        self.assertEqual(december['month_cost'], 1420)
        self.assertEqual(december['balance'], 6580)
        self.assertAlmostEqual(december['savings_rate'], 6580 / 8000)
        self.assertEqual(december['annual_paid'], 998)
        waterfall = result['waterfall']
        self.assertEqual(
            waterfall['cash_spent'] + waterfall['reserve_contributions']
            - waterfall['reserve_settled'] - waterfall['reserve_released'],
            waterfall['month_cost'])
        self.assertEqual(waterfall['annual_paid'], 998)
        self.assertAlmostEqual(
            sum(c['total'] for c in result['categories']),
            result['summary']['month_cost'], places=2)
        food = next(c for c in result['categories'] if c['id'] == self.food)
        self.assertEqual(food['values'], [1000, 1100, 1300])
        self.assertEqual(food['total'], 3400)
        self.assertEqual(food['selected_plan'], 1200)
        self.assertEqual(food['median3'], 1000)
        self.assertEqual(food['deviation'], 300)
        self.assertEqual(result['categories'][0]['id'], self.food)
        self.assertEqual(len(result['chart']), 12)
        self.assertEqual(result['chart'][-1]['month_cost_avg3'],
                         round((1000 + 1100 + 1420) / 3, 2))

    def test_periods_and_empty_month(self):
        self.seed_quarter()
        self.assertEqual(analysis.analysis('month', '2026-12')['months'], ['2026-12'])
        year = analysis.analysis('year', '2026-12')
        self.assertEqual((year['months'][0], year['months'][-1], len(year['months'])),
                         ('2026-01', '2026-12', 12))
        last12 = analysis.analysis('12m', '2026-12')
        self.assertEqual((last12['months'][0], last12['months'][-1]),
                         ('2026-01', '2026-12'))
        empty = analysis.analysis('month', '2020-01')
        self.assertFalse(empty['series'][0]['has_data'])
        self.assertIsNone(empty['series'][0]['savings_rate'])
        self.assertEqual(empty['summary']['month_cost'], 0)

    def test_invalid_input(self):
        with self.assertRaises(Exception):
            analysis.analysis('week', '2026-12')
        with self.assertRaises(Exception):
            analysis.analysis('month', '2026-13')
