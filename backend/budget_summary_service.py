"""Shared definitions for actual balances, monthly spending and unplanned funds."""

import calendar
from datetime import date
from budget_category_hierarchy_service import category_workspace


def reserve_budget_costs(db, first, end):
    """Reserve part of the month cost; see budget_month_cost_service."""
    from budget_month_cost_service import month_cost_breakdown
    breakdown = month_cost_breakdown(db, first, end)
    return {key: breakdown[key] for key in
            ('reserve_adjustment', 'reserve_contributions', 'reserve_released', 'reserve_settled')}


def period_spending(db, month, today=None):
    """Cash spending and month cost recorded through today.

    ``spent``/``cash_spent`` is money that left the accounts;
    ``budget_spent``/``month_cost`` is the budget headline figure from
    the shared breakdown. Future entries and own transfers are excluded.
    """
    from budget_month_cost_service import month_cost_breakdown
    today = today or date.today()
    first = month + '-01'
    month_end = f"{month}-{calendar.monthrange(*map(int, month.split('-')))[1]:02d}"
    through = min(today.isoformat(), month_end)
    flows = db.execute('''SELECT COUNT(*) FROM budget_entries_v2
        WHERE kind='EXPENSE' AND date BETWEEN ? AND ?''',
        (first, through)).fetchone()
    breakdown = month_cost_breakdown(db, first, through)
    return {
        'first': first, 'through': through if through >= first else None,
        'spent': breakdown['cash_spent'], 'cash_spent': breakdown['cash_spent'],
        'refunds': breakdown['refunds'], 'expense_count': flows[0],
        'reserve_adjustment': breakdown['reserve_adjustment'],
        'reserve_contributions': breakdown['reserve_contributions'],
        'reserve_released': breakdown['reserve_released'],
        'reserve_settled': breakdown['reserve_settled'],
        'budget_spent': breakdown['month_cost'], 'month_cost': breakdown['month_cost'],
        'month_cost_breakdown': breakdown,
    }


def month_income_cost(db,month,spent):
    """Costs financed from this month's income, plus investments.

    Distinct from the month cost: releasing or spending savings put
    aside in earlier months does not burden this month's income, and a
    released surplus is not new income. The headline month cost lives
    in budget_month_cost_service.
    """
    rows=db.execute('''SELECT m.reserve_id,
        SUM(CASE WHEN m.kind='ADD' THEN m.budget_cost_cents ELSE 0 END) contributed,
        SUM(CASE WHEN m.kind='RELEASE' THEN -m.budget_cost_cents
            WHEN m.kind='SPEND' THEN MAX(0,-m.budget_cost_cents-COALESCE(e.amount_cents,0)) ELSE 0 END) released,
        SUM(CASE WHEN m.kind='SPEND' THEN MIN(-m.budget_cost_cents,COALESCE(e.amount_cents,0)) ELSE 0 END) settled
        FROM budget_reserve_movements m LEFT JOIN budget_entries_v2 e ON e.id=m.budget_entry_id
        WHERE substr(m.date,1,7)=? GROUP BY m.reserve_id''',(month,)).fetchall()
    newly_allocated=sum(max(0,r['contributed']-r['released']) for r in rows)/100
    settled=sum(r['settled'] for r in rows)/100
    invested=db.execute("SELECT COALESCE(SUM(amount_cents),0)/100.0 FROM budget_investment_transfers WHERE direction='OUT' AND COALESCE(counts_as_month_cost,1)=1 AND substr(date,1,7)=?",(month,)).fetchone()[0]
    return round(spent+newly_allocated-settled+invested,2),round(invested,2)


def monthly_budget_totals(db, month):
    from budget_reserves_service import reserved_cents
    from expected_income_service import pending_amount_cents
    from budget_planning_service import reserve_plans
    balance = db.execute('SELECT COALESCE(SUM(balance), 0) FROM budget_accounts').fetchone()[0]
    flows = db.execute('''
        SELECT COALESCE(SUM(CASE WHEN kind = 'INCOME' THEN amount_cents ELSE 0 END), 0),
               COALESCE(SUM(CASE WHEN kind = 'EXPENSE' THEN amount_cents ELSE 0 END), 0)
        FROM budget_entries_v2 WHERE substr(date, 1, 7) = ?
    ''', (month,)).fetchone()
    planned = round(sum(c['planned'] for c in category_workspace(db, month) if c['parent_id'] is None), 2)
    month_end = f"{month}-{calendar.monthrange(*map(int, month.split('-')))[1]:02d}"
    later = db.execute('''
        SELECT COALESCE(SUM(cash_effect * CASE WHEN kind = 'INCOME' THEN amount_cents ELSE -amount_cents END), 0)
        FROM budget_entries_v2 WHERE date > ?
    ''', (month_end,)).fetchone()[0]
    later += db.execute('''
        SELECT COALESCE(SUM(CASE WHEN direction = 'IN' THEN amount_cents ELSE -amount_cents END), 0)
        FROM budget_investment_transfers WHERE date > ?
    ''', (month_end,)).fetchone()[0]
    from budget_month_cost_service import month_cost_breakdown
    breakdown = month_cost_breakdown(db, month+'-01', month_end)
    income, spent = breakdown['income'], breakdown['cash_spent']
    later += db.execute('SELECT COALESCE(SUM(difference_cents),0) FROM budget_account_reconciliations WHERE date>?', (month_end,)).fetchone()[0]
    reserved = reserved_cents(db, through=month_end) / 100
    allocation = {key: breakdown[key] for key in
                  ('reserve_adjustment', 'reserve_contributions', 'reserve_released', 'reserve_settled')}
    expected_income = pending_amount_cents(db, month+'-01', month_end) / 100
    monthly_reserves=reserve_plans(db,month)
    reserve_remaining = round(sum(r['remaining'] for r in monthly_reserves),2)
    from budget_bill_schedule import due_in_month,amount_cents
    from budget_bill_funding import occurrence
    covered={}
    bill_reserve_ids=set()
    for bill in db.execute('SELECT * FROM budget_bills_v2 WHERE active=1 AND reserve_id IS NOT NULL'):
        if due_in_month(bill,month):
            bill_reserve_ids.add(bill['reserve_id'])
            value=occurrence(db,bill,month)
            reserve=db.execute('SELECT open_ended FROM budget_reserves WHERE id=?',(bill['reserve_id'],)).fetchone()
            if not value['paid'] and reserve and not reserve['open_ended']:
                covered[bill['reserve_id']]=value['unfunded_cents']
    # A bill due this month already includes its unfunded portion in the category
    # plan. A monthly reserve contribution earmarking that portion is the same cost.
    categories=category_workspace(db,month)
    from budget_loan_plan_service import items as loan_items
    loans,loan_warnings=loan_items(db,month)
    from budget_commitments_service import pending_by_root
    outstanding=pending_by_root(db,month,categories,loans)
    reserve_remaining_by_root={c['id']:0 for c in categories if c['parent_id'] is None}
    reserve_funded_by_root={c['id']:0 for c in categories if c['parent_id'] is None}
    category_to_root={c['id']:(c['parent_id'] or c['id']) for c in categories}
    reserve_extra_cents=0
    for reserve in monthly_reserves:
        if reserve.get('monthly_amount') is not None and not reserve.get('open_ended'):
            continue
        remaining_cents=max(0,round(reserve['remaining']*100)-covered.get(reserve['reserve_id'],0))
        funded_cents=max(0,round(reserve.get('funded',0)*100))
        root_id=category_to_root.get(reserve.get('category_id')) if reserve.get('category_id') is not None else None
        # A bill-linked reserve with a category is already represented by the
        # bill's funded/unfunded category coverage, so its goal allocation must
        # not be applied a second time. A reserve without a category has no such
        # coverage, so its remaining plan is still unplanned money (extra).
        if root_id is not None and reserve['reserve_id'] in bill_reserve_ids:
            continue
        if root_id in reserve_remaining_by_root:
            reserve_remaining_by_root[root_id]+=remaining_cents
            # Every deposit already counts in its category's spent (the
            # shared month-cost ledger), so it must not be removed from
            # the remaining plan a second time, flagged or not.
        else:
            reserve_extra_cents+=remaining_cents
    remaining=round(sum(max(0,round(c['remaining']*100)-reserve_funded_by_root[c['id']],outstanding.get(c['id'],0),reserve_remaining_by_root[c['id']]) for c in categories if c['parent_id'] is None)/100+outstanding.get(None,0)/100,2)
    reserve_extra=round(reserve_extra_cents/100,2)
    planned=round(planned+sum(l['amount'] for l in loans if l['category_id'] is None),2)
    month_cost,month_invested=month_income_cost(db,month,spent)
    income_total=round(income+expected_income,2)
    remaining_month_plan=round(remaining+reserve_extra,2)
    from budget_account_types import totals as account_totals
    return {
        **account_totals(db),
        'monthly_income_total':income_total,'monthly_income_cost':month_cost,
        'monthly_income_remaining_plan':remaining_month_plan,'monthly_invested':month_invested,
        'monthly_income_to_plan':round(income_total-month_cost-remaining_month_plan,2),
        'period_spending': period_spending(db, month),
        'balance': round(balance, 2), 'income': income, 'planned': planned, 'spent': spent,
        'expected_income': expected_income,
        'refunds': breakdown['refunds'], 'remaining_commitments': remaining, 'loan_warnings': loan_warnings,
        'available_now': round(balance-reserved_cents(db)/100,2), 'reserve_plan_remaining': reserve_remaining,
        'reserve_plan_extra': reserve_extra,
        **allocation, 'budget_spent': breakdown['month_cost'],
        'cash_spent': breakdown['cash_spent'], 'month_cost': breakdown['month_cost'],
        'month_cost_breakdown': breakdown,
        'budget_net': round(income-breakdown['month_cost'],2),
        'remaining_in_plan': round(planned-breakdown['month_cost'],2),
        'reserved': reserved,
        'to_plan': round(balance - later / 100 + expected_income - remaining - reserved-reserve_extra, 2),
    }
