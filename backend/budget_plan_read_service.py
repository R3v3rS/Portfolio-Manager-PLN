"""Read-only allocation of shared category limits; no money is moved here."""
from collections import defaultdict


def category_details(db, month, categories, bills, loans, reserves):
    daily = defaultdict(int)
    media_ids = {r['category_id'] for r in reserves
                 if r.get('monthly_amount') is not None and not r.get('open_ended')}
    # Refunds inherit the original payment's role, also when it was in an older month.
    for row in db.execute('''SELECT l.category_id,l.amount_cents,e.kind,r.purchase_entry_id,
            EXISTS(SELECT 1 FROM budget_bill_payments_v2 p WHERE p.entry_id=COALESCE(r.purchase_entry_id,e.id)) bill,
            EXISTS(SELECT 1 FROM loan_installment_payments p WHERE p.budget_entry_id=COALESCE(r.purchase_entry_id,e.id)
                UNION ALL SELECT 1 FROM loan_overpayments p WHERE p.budget_entry_id=COALESCE(r.purchase_entry_id,e.id)) loan,
            EXISTS(SELECT 1 FROM budget_reserve_movements p WHERE p.budget_entry_id=COALESCE(r.purchase_entry_id,e.id)) reserve
        FROM budget_entry_lines_v2 l JOIN budget_entries_v2 e ON e.id=l.entry_id
        LEFT JOIN budget_purchase_refunds r ON r.entry_id=e.id
        WHERE substr(e.date,1,7)=? AND (e.kind='EXPENSE' OR r.entry_id IS NOT NULL) AND e.annual_expense_id IS NULL''', (month,)):
        if row['bill'] or row['loan'] or row['reserve'] or row['category_id'] in media_ids:
            continue
        daily[row['category_id']] += row['amount_cents'] * (-1 if row['purchase_entry_id'] else 1)
    pending = defaultdict(int)
    media_left = defaultdict(int)
    goal_planned = defaultdict(int)
    goal_funded = defaultdict(int)
    goal_left = defaultdict(int)
    bill_reserve_ids = {bill.get('reserve_id') for bill in bills if bill.get('reserve_id') is not None}
    goal_cost = defaultdict(int)
    for bill in bills:
        if bill['status'] != 'PAID' and bill['reserve_id'] not in {
                r['reserve_id'] for r in reserves if r['category_id'] in media_ids}:
            pending[bill['category_id']] += round(bill.get('unfunded', bill['amount']) * 100)
    for loan in loans:
        if not loan['paid']:
            pending[loan['category_id']] += round(loan['amount'] * 100)
    for reserve in reserves:
        if reserve['category_id'] in media_ids:
            media_left[reserve['category_id']] += round(reserve['remaining'] * 100)
        elif (reserve.get('category_id') is not None and reserve['reserve_id'] not in bill_reserve_ids
              and (reserve.get('monthly_amount') is None or reserve.get('open_ended'))):
            goal_planned[reserve['category_id']] += round(reserve['planned'] * 100)
            goal_funded[reserve['category_id']] += round(reserve['funded'] * 100)
            goal_left[reserve['category_id']] += round(reserve['remaining'] * 100)
            if reserve.get('funding_counts_as_cost'):
                goal_cost[reserve['category_id']] += round(reserve['funded'] * 100)
    result = {}
    for category in categories:
        ids = [category['id'], *[c['id'] for c in categories if c['parent_id'] == category['id']]]
        # planned_bills is the unfunded part; the covered part is still a
        # planned payment, funded by this month's deposit or earlier ones.
        payments_planned = category['planned_bills'] + category.get('reserve_covered', 0)
        planned = max(0, round((category['planned'] - payments_planned) * 100))
        spent = sum(daily[i] + goal_cost[i] for i in ids)
        linked_plan = sum(goal_planned[i] for i in ids)
        linked_funded = sum(goal_funded[i] for i in ids)
        linked_left = sum(goal_left[i] for i in ids)
        left = max(0, round(category['remaining'] * 100)
                   - sum(pending[i] + media_left[i] for i in ids) - linked_plan)
        result[category['id']] = dict(
            ordinary_planned=max(0, planned-linked_plan)/100, ordinary_spent=spent/100, ordinary_remaining=left/100,
            payments_planned=payments_planned, payments_pending=sum(pending[i] for i in ids)/100,
            media_remaining=sum(media_left[i] for i in ids)/100,
            goal_reserve_planned=linked_plan/100, goal_reserve_funded=linked_funded/100,
            goal_reserve_remaining=linked_left/100,
            ordinary_over=max(0, spent-planned)/100,
        )
    return result
