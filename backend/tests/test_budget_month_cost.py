"""Invariants of the single month-cost definition.

Cash spending ("Wydatki z konta") and month cost ("Koszt miesiąca")
come from budget_month_cost_service; every view must agree with them:
root categories sum to the month cost, what is left in the plan is
plan minus month cost, and the month balance is income minus month
cost.
"""
import unittest
from datetime import date

from database import get_db
from tests import test_budget_planning as fixtures
from tests.test_budget_reserves import FrozenDate


class MonthCostInvariantsTest(unittest.TestCase):
    setUp = fixtures.BudgetPlanningTest.setUp
    result = fixtures.BudgetPlanningTest.result
    get_workspace = fixtures.BudgetPlanningTest.get_workspace
    expense = fixtures.BudgetPlanningTest.expense
    income = fixtures.BudgetPlanningTest.income
    create_reserve = fixtures.BudgetPlanningTest.create_reserve
    item = fixtures.BudgetPlanningTest.item
    move = fixtures.BudgetPlanningTest.move

    def assert_invariants(self, month='2026-10'):
        workspace = self.get_workspace(month)
        totals = workspace['totals']
        roots = [c for c in workspace['categories'] if c['parent_id'] is None]
        self.assertAlmostEqual(sum(c['spent'] for c in roots), totals['month_cost'], places=2)
        self.assertAlmostEqual(sum(c['month_cost'] for c in roots), totals['month_cost'], places=2)
        self.assertAlmostEqual(sum(c['cash_spent'] for c in roots), totals['cash_spent'], places=2)
        self.assertEqual(totals['budget_spent'], totals['month_cost'])
        self.assertEqual(totals['spent'], totals['cash_spent'])
        self.assertAlmostEqual(
            totals['remaining_in_plan'], totals['planned'] - totals['month_cost'], places=2)
        self.assertAlmostEqual(
            totals['budget_net'], totals['income'] - totals['month_cost'], places=2)
        breakdown = totals['month_cost_breakdown']
        self.assertAlmostEqual(
            breakdown['entries_gross'] - breakdown['refunds']
            + breakdown['reserve_contributions']
            - breakdown['reserve_settled'] - breakdown['reserve_released'],
            totals['month_cost'], places=2)
        return workspace

    def test_deposits_flagged_unflagged_and_monthly_all_count_once(self):
        flagged = self.create_reserve(
            name='Ubezpieczenie mieszkania', category_id=self.category,
            funding_counts_as_cost=True)
        plain = self.create_reserve(name='Wakacje', category_id=self.category)
        monthly = self.create_reserve(
            name='Prąd', monthly_amount=250, category_id=self.category)
        self.result(self.move(flagged, 'ADD', 120), 201)
        self.result(self.move(plain, 'ADD', 85), 201)
        self.result(self.move(monthly, 'ADD', 250), 201)
        self.expense(180, day='2026-10-03')
        workspace = self.assert_invariants()
        totals = workspace['totals']
        # Cash left the account only for the expense; the month cost also
        # carries every deposit put aside in the month.
        self.assertEqual(totals['cash_spent'], 180)
        self.assertEqual(totals['month_cost'], 180 + 120 + 85 + 250)
        self.assertEqual(totals['reserve_contributions'], 455)

    def test_payment_from_reserve_does_not_charge_the_payment_month_again(self):
        reserve = self.create_reserve(category_id=self.category)
        self.result(self.move(reserve, 'ADD', 200), 201)
        self.assert_invariants()
        FrozenDate.current = date(2026, 11, 3)
        self.result(self.move(reserve, 'SPEND', 225), 201)
        workspace = self.assert_invariants('2026-11')
        totals = workspace['totals']
        # 225 left the account, but 200 was already the October cost;
        # only the uncovered 25 burdens November.
        self.assertEqual(totals['cash_spent'], 225)
        self.assertEqual(totals['month_cost'], 25)
        self.assertEqual(totals['reserve_settled'], 200)
        category = next(c for c in workspace['categories'] if c['id'] == self.category)
        self.assertEqual((category['cash_spent'], category['month_cost']), (225, 25))

    def test_release_refunds_the_month_cost(self):
        reserve = self.create_reserve(category_id=self.category)
        self.result(self.move(reserve, 'ADD', 200), 201)
        FrozenDate.current = date(2026, 11, 3)
        self.result(self.move(reserve, 'RELEASE', 50), 201)
        totals = self.assert_invariants('2026-11')['totals']
        self.assertEqual((totals['cash_spent'], totals['month_cost']), (0, -50))
        self.assertEqual(totals['reserve_released'], 50)

    def test_reserve_without_category_still_reconciles(self):
        reserve = self.create_reserve()
        self.result(self.move(reserve, 'ADD', 150), 201)
        self.expense(40, day='2026-10-03')
        totals = self.assert_invariants()['totals']
        self.assertEqual((totals['cash_spent'], totals['month_cost']), (40, 190))


if __name__ == '__main__':
    unittest.main()
