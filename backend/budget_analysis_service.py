"""Comparative monthly/yearly analysis built on the one month-cost ledger.

Every number comes from ``budget_month_cost_service.month_cost_breakdown``
and the category workspace that shares it, so the analysis can never show
a different "wydane" than the budget itself. Annual expenses stay outside
the month cost and are reported separately in the waterfall.
"""
import calendar
import re
from datetime import date
from statistics import median

from api.exceptions import ValidationError
from database import get_db
from budget_category_hierarchy_service import category_workspace
from budget_month_cost_service import month_cost_breakdown

PERIODS = ('month', 'quarter', 'year', '12m')
_MONTH = re.compile(r'^\d{4}-(0[1-9]|1[0-2])$')


def _shift(month, delta):
    year, current = map(int, month.split('-'))
    total = year * 12 + (current - 1) + delta
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def _bounds(month):
    last = calendar.monthrange(*map(int, month.split('-')))[1]
    return month + '-01', f"{month}-{last:02d}"


def _period_months(period, anchor):
    if period == 'month':
        return [anchor]
    if period == 'quarter':
        year, current = map(int, anchor.split('-'))
        first = f"{year:04d}-{(current - 1) // 3 * 3 + 1:02d}"
        return [_shift(first, i) for i in range(3)]
    if period == 'year':
        return [f"{anchor[:4]}-{i:02d}" for i in range(1, 13)]
    return [_shift(anchor, i) for i in range(-11, 1)]


def _month_row(db, month, cache):
    if month in cache:
        return cache[month]
    first, end = _bounds(month)
    breakdown = month_cost_breakdown(db, first, end)
    roots = [c for c in category_workspace(db, month) if c['parent_id'] is None]
    from budget_loan_plan_service import items as loan_items
    loans, _ = loan_items(db, month)
    plan = round(sum(c['planned'] for c in roots)
                 + sum(l['amount'] for l in loans if l['category_id'] is None), 2)
    annual_paid = db.execute(
        "SELECT COALESCE(SUM(amount_cents),0) FROM budget_entries_v2 "
        "WHERE kind='EXPENSE' AND annual_expense_id IS NOT NULL AND date BETWEEN ? AND ?",
        (first, end)).fetchone()[0] / 100
    entries = db.execute(
        'SELECT COUNT(*) FROM budget_entries_v2 WHERE date BETWEEN ? AND ?',
        (first, end)).fetchone()[0]
    income, cost = breakdown['income'], breakdown['month_cost']
    row = {
        'month': month,
        'has_data': bool(entries or breakdown['reserve_contributions']
                         or breakdown['reserve_settled'] or breakdown['reserve_released']),
        'income': income,
        'cash_spent': breakdown['cash_spent'],
        'month_cost': cost,
        'balance': round(income - cost, 2),
        'savings_rate': round((income - cost) / income, 4) if income else None,
        'plan': plan,
        'plan_accuracy': round(cost / plan, 4) if plan else None,
        'annual_paid': round(annual_paid, 2),
        'breakdown': breakdown,
        'categories': {c['id']: {'name': c['name'], 'cost': c['month_cost'],
                                 'planned': c['planned']} for c in roots},
    }
    cache[month] = row
    return row


def _public(row):
    return {key: row[key] for key in
            ('month', 'has_data', 'income', 'cash_spent', 'month_cost', 'balance',
             'savings_rate', 'plan', 'plan_accuracy', 'annual_paid')}


def analysis(period='month', anchor=None):
    if period not in PERIODS:
        raise ValidationError('Wybierz okres: miesiąc, kwartał, rok albo 12 miesięcy.')
    anchor = anchor or date.today().isoformat()[:7]
    if not _MONTH.match(anchor):
        raise ValidationError('Miesiąc kotwiczny podaj w formacie RRRR-MM.')
    db = get_db()
    cache = {}
    months = _period_months(period, anchor)
    rows = [_month_row(db, month, cache) for month in months]
    selected = _month_row(db, anchor, cache)

    # Chart context: 12 months ending at the last period month, with a
    # 3-month moving average that also looks two months further back.
    chart_months = [_shift(months[-1], i) for i in range(-11, 1)]
    chart = []
    for month in chart_months:
        window = [_month_row(db, _shift(month, i), cache) for i in (-2, -1, 0)]
        chart.append({**_public(_month_row(db, month, cache)),
                      'month_cost_avg3': round(sum(r['month_cost'] for r in window) / 3, 2),
                      'balance_avg3': round(sum(r['balance'] for r in window) / 3, 2)})

    total_income = round(sum(r['income'] for r in rows), 2)
    total_cost = round(sum(r['month_cost'] for r in rows), 2)
    total_plan = round(sum(r['plan'] for r in rows), 2)
    summary = {
        'income': total_income,
        'cash_spent': round(sum(r['cash_spent'] for r in rows), 2),
        'month_cost': total_cost,
        'month_cost_avg': round(total_cost / len(rows), 2),
        'balance': round(total_income - total_cost, 2),
        'savings_rate': round((total_income - total_cost) / total_income, 4)
                        if total_income else None,
        'plan': total_plan,
        'plan_accuracy': round(total_cost / total_plan, 4) if total_plan else None,
        'annual_paid': round(sum(r['annual_paid'] for r in rows), 2),
    }

    breakdown = selected['breakdown']
    waterfall = {
        'month': anchor,
        'income': breakdown['income'],
        'cash_spent': breakdown['cash_spent'],
        'reserve_contributions': breakdown['reserve_contributions'],
        'reserve_settled': breakdown['reserve_settled'],
        'reserve_released': breakdown['reserve_released'],
        'month_cost': breakdown['month_cost'],
        'balance': round(breakdown['income'] - breakdown['month_cost'], 2),
        'annual_paid': selected['annual_paid'],
    }

    previous = [_month_row(db, _shift(anchor, i), cache) for i in (-3, -2, -1)]
    category_ids = []
    for row in [*rows, selected]:
        for category_id in row['categories']:
            if category_id not in category_ids:
                category_ids.append(category_id)
    categories = []
    for category_id in category_ids:
        values = [round(row['categories'].get(category_id, {}).get('cost', 0), 2)
                  for row in rows]
        total = round(sum(values), 2)
        current = selected['categories'].get(category_id, {})
        median3 = round(median(
            [row['categories'].get(category_id, {}).get('cost', 0) for row in previous]), 2)
        cost = round(current.get('cost', 0), 2)
        name = next((row['categories'][category_id]['name']
                     for row in reversed([*rows, selected])
                     if category_id in row['categories']), 'Kategoria')
        categories.append({
            'id': category_id, 'name': name, 'values': values,
            'total': total, 'average': round(total / len(rows), 2),
            'share': round(total / total_cost, 4) if total_cost else None,
            'selected_cost': cost,
            'selected_plan': round(current.get('planned', 0), 2),
            'median3': median3,
            'deviation': round(cost - median3, 2),
        })
    categories.sort(key=lambda c: -abs(c['deviation']))

    return {
        'period': period, 'anchor': anchor, 'months': months,
        'series': [_public(row) for row in rows],
        'chart': chart, 'summary': summary,
        'waterfall': waterfall, 'categories': categories,
    }
