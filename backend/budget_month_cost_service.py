"""One definition of monthly spending, shared by every budget view.

Two numbers, always computed here and nowhere else:

- ``cash_spent`` ("Wydatki z konta"): expense entries minus purchase
  refunds. Cash that actually left the accounts in the period.
- ``month_cost`` ("Koszt miesiąca"): the budget's headline figure.
  ``cash_spent`` plus deposits to reserves (flagged
  ``funding_counts_as_cost`` reserves, monthly envelopes and plain
  set-asides alike
  envelopes), minus payments settled from those reserves and amounts
  released back from them. Putting money aside is the cost of the month
  it is put aside; paying from the reserve does not charge the month
  again. This holds for every reserve: ``funding_counts_as_cost`` only
  chooses presentation in the month-plan table (the deposit shown with
  its category instead of the set-asides row), never whether the
  deposit is a cost. Totals already counted every deposit before this
  unification; categories now use the same ledger.

Annual expenses (``annual_expense_id``) stay outside both numbers, as
before. Category spending is the same ledger split by category, so the
sum over root categories always equals ``month_cost``.
"""
from collections import defaultdict

# Every reserve deposit is a month cost and every settlement relieves
# its payment month, flagged or not; see the module docstring.
COUNTED_RESERVE = "1=1"


def _reserve_sums(db, first, end, pln_only=False):
    currency = " AND UPPER(COALESCE(a.currency,'PLN'))='PLN'" if pln_only else ''
    return db.execute(f'''SELECT
        COALESCE(SUM(CASE WHEN m.kind='ADD' THEN m.budget_cost_cents ELSE 0 END),0),
        COALESCE(SUM(CASE WHEN m.kind='SPEND' THEN -m.budget_cost_cents ELSE 0 END),0),
        COALESCE(SUM(CASE WHEN m.kind='RELEASE' THEN -m.budget_cost_cents ELSE 0 END),0)
        FROM budget_reserve_movements m
        JOIN budget_reserves r ON r.id=m.reserve_id
        JOIN budget_accounts a ON a.id=m.account_id
        WHERE {COUNTED_RESERVE} AND m.date BETWEEN ? AND ?{currency}''',
        (first, end)).fetchone()


def month_cost_breakdown(db, first, end, pln_only=False):
    """Cash spending and month cost for a period, with the full breakdown.

    Amounts are returned in złoty; ``*_cents`` twins keep exact integers
    for callers that reconcile category sums.
    """
    from budget_refunds_service import flows
    income_cents, cash_cents, refunds_cents = flows(db, first, end, pln_only=pln_only)
    contributions, settled, released = _reserve_sums(db, first, end, pln_only)
    adjustment = contributions - settled - released
    month_cost_cents = cash_cents + adjustment
    return dict(
        income=income_cents / 100,
        entries_gross=(cash_cents + refunds_cents) / 100,
        refunds=refunds_cents / 100,
        cash_spent=cash_cents / 100,
        reserve_contributions=contributions / 100,
        reserve_settled=settled / 100,
        reserve_released=released / 100,
        reserve_adjustment=adjustment / 100,
        month_cost=month_cost_cents / 100,
        cash_spent_cents=cash_cents,
        month_cost_cents=month_cost_cents,
    )


def _unassigned_id(db):
    row = db.execute(
        'SELECT id FROM budget_categories_v2 WHERE is_unassigned=1 ORDER BY id LIMIT 1'
    ).fetchone()
    return row[0] if row else None


def _reserve_category(db, movement):
    if movement['category_id'] is not None:
        return movement['category_id']
    # A reserve without its own category still belongs to the bill it
    # funds; only a truly unlinked reserve lands in unassigned.
    row = db.execute(
        'SELECT category_id FROM budget_bills_v2 WHERE reserve_id=? ORDER BY active DESC, id LIMIT 1',
        (movement['reserve_id'],)).fetchone()
    return row[0] if row else _unassigned_id(db)


def category_cost_adjustments(db, first, end, pln_only=False):
    """Reserve part of the month cost, attributed to categories (cents).

    Deposits and releases land in the reserve's category. A settled
    payment is subtracted where the payment entry was categorised, in
    proportion to its lines, so the category that shows the payment is
    the one relieved of its covered part. Anything without a category
    falls to the unassigned category, keeping the root-category sum
    equal to the month cost.
    """
    currency = " AND UPPER(COALESCE(a.currency,'PLN'))='PLN'" if pln_only else ''
    result = defaultdict(int)
    movements = db.execute(f'''SELECT m.kind, m.budget_cost_cents, m.budget_entry_id, m.reserve_id,
            r.category_id
        FROM budget_reserve_movements m
        JOIN budget_reserves r ON r.id=m.reserve_id
        JOIN budget_accounts a ON a.id=m.account_id
        WHERE {COUNTED_RESERVE} AND m.date BETWEEN ? AND ?{currency}''',
        (first, end)).fetchall()
    for movement in movements:
        amount = movement['budget_cost_cents']
        if not amount:
            continue
        if movement['kind'] == 'SPEND' and movement['budget_entry_id']:
            lines = db.execute(
                'SELECT category_id, amount_cents FROM budget_entry_lines_v2 WHERE entry_id=?',
                (movement['budget_entry_id'],)).fetchall()
            total = sum(line['amount_cents'] for line in lines)
            if lines and total:
                # Proportional split with largest-remainder rounding so the
                # parts always add up to the settled amount exactly.
                shares = []
                allocated = 0
                for line in lines:
                    exact = amount * line['amount_cents'] / total
                    share = int(exact) if exact >= 0 else -int(-exact)
                    shares.append([line['category_id'], share, abs(exact - share)])
                    allocated += share
                remainder = amount - allocated
                step = 1 if remainder > 0 else -1
                for share in sorted(shares, key=lambda s: -s[2])[:abs(remainder)]:
                    share[1] += step
                for category_id, share, _ in shares:
                    result[category_id] += share
                continue
        result[_reserve_category(db, movement)] += amount
    return dict(result)
