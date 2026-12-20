"""Annual expenses paid outside the monthly plan; they never inflate month cost."""
from datetime import date, datetime, timezone

from api.exceptions import ApiError, NotFoundError, ValidationError
from database import get_db
from budget_category_hierarchy_service import category_options
from budget_reserves_service import _request_id, _fingerprint
from routes_budget_workspace import cents, day_value, insert_entry, positive_id, text_field


def _now():
    return datetime.now(timezone.utc).isoformat()


def _row(db, expense_id, version=None):
    row = db.execute('SELECT * FROM budget_annual_expenses WHERE id=?', (expense_id,)).fetchone()
    if not row:
        raise NotFoundError('Wydatek roczny nie istnieje.')
    if version is not None and (type(version) is not int or version != row['version']):
        raise ApiError('annual_expense_version_conflict',
                       'Wydatek roczny został zmieniony. Odśwież dane przed kolejnym zapisem.', status=409)
    return row


def _version(data):
    if type(data.get('version')) is not int:
        raise ValidationError('Brak wersji wydatku rocznego. Odśwież dane.')
    return data['version']


def _year(value):
    if isinstance(value, bool):
        raise ValidationError('Rok musi być liczbą.')
    try:
        year = int(value)
    except (TypeError, ValueError):
        raise ValidationError('Rok musi być liczbą.') from None
    if not 2000 <= year <= 2100:
        raise ValidationError('Rok musi mieścić się w zakresie 2000–2100.')
    return year


def _account(db, account_id):
    row = db.execute('SELECT * FROM budget_accounts WHERE id=?', (account_id,)).fetchone()
    if not row:
        raise NotFoundError('Konto budżetowe nie istnieje.')
    return row


def _fields(db, data):
    name = text_field(data.get('name'), 'Nazwa wydatku', 120)
    notes = data.get('notes', '')
    if not isinstance(notes, str) or len(notes) > 2000:
        raise ValidationError('Opis może mieć najwyżej 2000 znaków.')
    planned = cents(data.get('amount'), 'Przewidywany koszt')
    year = _year(data.get('year'))
    account_id = positive_id(data.get('account_id'), 'konto')
    _account(db, account_id)
    category_id = None
    if data.get('category_id') is not None:
        category_id = positive_id(data.get('category_id'), 'kategoria')
        if not db.execute('SELECT 1 FROM budget_categories_v2 WHERE id=? AND is_unassigned=0', (category_id,)).fetchone():
            raise ValidationError('Wybierz kategorię wydatku.')
    due_date = data.get('due_date')
    if due_date is not None:
        due_date = day_value(due_date)
    return name, notes.strip(), planned, year, account_id, category_id, due_date


def save(data, expense_id=None):
    db = get_db()
    name, notes, planned, year, account_id, category_id, due_date = _fields(db, data)
    now = _now()
    try:
        db.execute('BEGIN IMMEDIATE')
        if expense_id is None:
            token, fingerprint = _request_id(data), _fingerprint(data)
            previous = db.execute('SELECT * FROM budget_annual_expenses WHERE request_id=?', (token,)).fetchone()
            if previous:
                if previous['request_payload'] != fingerprint:
                    raise ApiError('annual_expense_request_conflict',
                                   'Ten zapis został już przyjęty z innymi danymi.', status=409)
                return dict(id=previous['id'])
            expense_id = db.execute('''INSERT INTO budget_annual_expenses
                (name,year,planned_cents,category_id,account_id,due_date,notes,request_id,request_payload,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?)''',
                (name, year, planned, category_id, account_id, due_date, notes, token, fingerprint, now, now)).lastrowid
        else:
            row = _row(db, expense_id, _version(data))
            if row['status'] != 'PLANNED':
                raise ValidationError('Opłacony wydatek roczny. Cofnij płatność, aby go zmienić.')
            db.execute('''UPDATE budget_annual_expenses SET name=?,year=?,planned_cents=?,category_id=?,account_id=?,
                due_date=?,notes=?,version=version+1,updated_at=? WHERE id=?''',
                (name, year, planned, category_id, account_id, due_date, notes, now, expense_id))
        db.commit()
        return dict(id=expense_id)
    except Exception:
        db.rollback()
        raise


def pay(expense_id, data):
    """Record the actual payment as an expense that stays out of the monthly cost."""
    from budget_category_service import unassigned_category
    db = get_db()
    token, now = _request_id(data), _now()
    try:
        db.execute('BEGIN IMMEDIATE')
        previous = db.execute('SELECT * FROM budget_entry_requests WHERE request_id=?', (token,)).fetchone()
        if previous:
            return dict(id=expense_id, entry_id=previous['entry_id'])
        row = _row(db, expense_id, _version(data))
        if row['status'] != 'PLANNED':
            raise ValidationError('Ten wydatek roczny nie jest już zaplanowany.')
        day = day_value(data.get('date') or date.today().isoformat())
        if day > date.today().isoformat():
            raise ValidationError('Płatność zapisz po jej wykonaniu. Przyszły wydatek pozostaje w planie.')
        account_id = positive_id(data.get('account_id') or row['account_id'], 'konto płatności')
        _account(db, account_id)
        amount = cents(data.get('amount'), 'Zapłacona kwota') if data.get('amount') is not None else row['planned_cents']
        category_id = data.get('category_id')
        category_id = positive_id(category_id, 'kategoria') if category_id is not None else (row['category_id'] or unassigned_category(db))
        if not db.execute('SELECT 1 FROM budget_categories_v2 WHERE id=?', (category_id,)).fetchone():
            raise NotFoundError('Kategoria nie istnieje.')
        entry = dict(account_id=account_id, kind='EXPENSE', amount_cents=amount, date=day,
                     description=row['name'], merchant=None,
                     lines=[dict(category_id=category_id, amount_cents=amount, label=row['name'])])
        entry_id = insert_entry(db, entry)
        db.execute('UPDATE budget_entries_v2 SET annual_expense_id=? WHERE id=?', (expense_id, entry_id))
        db.execute('INSERT INTO budget_entry_requests VALUES(?,?,?)', (token, _fingerprint(entry), entry_id))
        db.execute("UPDATE budget_annual_expenses SET status='DONE',paid_entry_id=?,paid_date=?,version=version+1,updated_at=? WHERE id=?",
                   (entry_id, day, now, expense_id))
        db.commit()
        return dict(id=expense_id, entry_id=entry_id)
    except Exception:
        db.rollback()
        raise
    finally:
        if db.in_transaction:
            db.rollback()


def unpay(expense_id, data):
    """Undo a recorded payment and return the item to the plan."""
    db, now = get_db(), _now()
    try:
        db.execute('BEGIN IMMEDIATE')
        row = _row(db, expense_id, _version(data))
        if row['status'] != 'DONE' or not row['paid_entry_id']:
            raise ValidationError('Ten wydatek roczny nie ma zapisanej płatności.')
        entry = db.execute('SELECT * FROM budget_entries_v2 WHERE id=?', (row['paid_entry_id'],)).fetchone()
        if entry:
            movement = entry['amount_cents'] if entry['kind'] == 'INCOME' else -entry['amount_cents']
            db.execute('UPDATE budget_accounts SET balance=ROUND(balance-?,2) WHERE id=?',
                       (movement * entry['cash_effect'] / 100, entry['account_id']))
            db.execute('DELETE FROM budget_entry_lines_v2 WHERE entry_id=?', (entry['id'],))
            db.execute('DELETE FROM budget_entries_v2 WHERE id=?', (entry['id'],))
        db.execute("UPDATE budget_annual_expenses SET status='PLANNED',paid_entry_id=NULL,paid_date=NULL,version=version+1,updated_at=? WHERE id=?",
                   (now, expense_id))
        db.commit()
        return dict(id=expense_id)
    except Exception:
        db.rollback()
        raise


def remove(expense_id, data):
    db = get_db()
    try:
        db.execute('BEGIN IMMEDIATE')
        row = _row(db, expense_id, _version(data))
        if row['status'] != 'PLANNED':
            raise ValidationError('Najpierw cofnij płatność tego wydatku rocznego.')
        db.execute('DELETE FROM budget_annual_expenses WHERE id=?', (expense_id,))
        db.commit()
        return dict(id=expense_id)
    except Exception:
        db.rollback()
        raise


def workspace(year=None):
    db, today = get_db(), date.today()
    year = _year(year) if year is not None else today.year
    accounts = [dict(id=r['id'], name=r['name'], balance=round(float(r['balance']), 2),
                     currency=r['currency'], account_type=r['account_type'])
                for r in db.execute('SELECT * FROM budget_accounts ORDER BY id')]
    rows = db.execute('''SELECT a.*,c.name category_name,acc.name account_name
        FROM budget_annual_expenses a
        LEFT JOIN budget_categories_v2 c ON c.id=a.category_id
        JOIN budget_accounts acc ON acc.id=a.account_id
        WHERE a.year=? ORDER BY a.due_date IS NULL,a.due_date,a.id''', (year,)).fetchall()
    items = [dict(id=row['id'], name=row['name'], year=row['year'], planned=row['planned_cents']/100,
                  category_id=row['category_id'], category_name=row['category_name'],
                  account_id=row['account_id'], account_name=row['account_name'],
                  due_date=row['due_date'], status=row['status'], notes=row['notes'],
                  paid_date=row['paid_date'], paid_entry_id=row['paid_entry_id'], version=row['version'])
             for row in rows]
    paid = db.execute('''SELECT COALESCE(SUM(e.amount_cents),0) FROM budget_annual_expenses a
        JOIN budget_entries_v2 e ON e.id=a.paid_entry_id WHERE a.year=?''', (year,)).fetchone()[0] / 100
    years = sorted({today.year, *[r[0] for r in db.execute('SELECT DISTINCT year FROM budget_annual_expenses')]})
    return dict(year=year, as_of=today.isoformat(), years=years, items=items,
                accounts=accounts, categories=category_options(db, include_unassigned=False),
                totals=dict(planned=round(sum(i['planned'] for i in items), 2), paid=round(paid, 2),
                            remaining=round(sum(i['planned'] for i in items if i['status'] == 'PLANNED'), 2),
                            count=len(items), done=sum(1 for i in items if i['status'] == 'DONE')))
