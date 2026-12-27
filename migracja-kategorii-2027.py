#!/usr/bin/env python3
"""
Migracja kategorii budzetu Portfolio-Manager-PLN od stycznia 2027.

Zasada: historia wpisow NIE jest przepisywana. Istniejace podkategorie sa
przenoszone/przemianowywane (zachowuja ID, wiec historia, rachunki, rezerwy
i reguly importu ida za nimi), tworzone sa brakujace kategorie, przepinane
sa dwa rachunki, zakladane rezerwy roczne i plany domyslne od 2027-01.

Uzycie (aplikacja musi byc WYLACZONA):
  python migracja-kategorii-2027.py backend\\portfolio.db            # dry-run, nic nie zapisuje
  python migracja-kategorii-2027.py backend\\portfolio.db --apply    # wykonanie + automatyczny backup

Opcjonalnie:
  --move-hotel   przepina jeden historyczny wpis "Hotel wakacje" na Przyjemnosci > Wakacje
                 (domyslnie historia bez zadnych zmian)
"""
import argparse
import json
import shutil
import sqlite3
import sys
import uuid
from datetime import datetime
from pathlib import Path

START_MONTH = "2027-01"
NOW = datetime.now().isoformat(timespec="seconds")

# Plan miesieczny w zlotych: (kategoria glowna, podkategoria, kwota, czy_rezerwa)
# Kategorie z rezerwa nie dostaja planu domyslnego - planem jest miesieczna rata rezerwy.
PLAN = [
    ("Dom", "Czynsz", 773, False),
    ("Dom", "Prąd", 250, False),
    ("Dom", "Gaz", 60, False),
    ("Dom", "Woda", 140, True),
    ("Dom", "Telefon i internet", 105, False),
    ("Dom", "Ubezpieczenie mieszkania", 120, True),
    ("Dom", "Chemia i środki czystości", 60, False),
    ("Dom", "Naprawy i wyposażenie", 50, True),
    ("Kredyt i raty", "Rata kredytu mieszkaniowego", 1264, False),
    ("Kredyt i raty", "Raty sprzętu", 88, False),
    ("Jedzenie", "Zakupy spożywcze", 1250, False),
    ("Dzieci", "Przedszkole", 686, False),
    ("Dzieci", "Zajęcia dodatkowe", 240, False),
    ("Dzieci", "Składki i prezenty", 80, False),
    ("Dzieci", "Odzież dzieci", 100, True),
    ("Transport", "Paliwo", 520, False),
    ("Transport", "Ubezpieczenie auta", 50, True),
    ("Transport", "Serwis i utrzymanie", 62, True),
    ("Transport", "Bilety i przejazdy", 40, False),
    ("Zdrowie", "Leki i apteka", 200, False),
    ("Zdrowie", "Fizjoterapia Remika", 70, False),
    ("Zdrowie", "Logopeda", 70, False),
    ("Zdrowie", "Wizyty dzieci", 60, False),
    ("Zdrowie", "Wizyty dorosłych", 50, True),
    ("Zdrowie", "Sport i aktywność", 70, False),
    ("Przyjemności", "Gry", 80, False),
    ("Przyjemności", "Przekąski i zamawiane", 120, False),
    ("Przyjemności", "Wakacje", 85, True),
    ("Przyjemności", "Prezenty i okazje", 50, True),
    ("Odzież i pielęgnacja", "Odzież dorosłych", 80, True),
    ("Odzież i pielęgnacja", "Kosmetyki", 80, False),
    ("Odzież i pielęgnacja", "Fryzjer", 70, False),
    ("Nieprzewidziane", "Kaucje", 100, False),
]

# Nowe rezerwy: (nazwa, glowna, podkategoria, rata miesieczna zl, cel zl, termin)
NEW_RESERVES = [
    ("Naprawy i wyposażenie", "Dom", "Naprawy i wyposażenie", 50, 600, "2027-12-31"),
    ("Odzież dzieci", "Dzieci", "Odzież dzieci", 100, 1200, "2027-09-01"),
    ("Ubezpieczenie auta", "Transport", "Ubezpieczenie auta", 50, 600, "2027-11-15"),
    ("Wizyty dorosłych", "Zdrowie", "Wizyty dorosłych", 50, 600, "2027-12-31"),
    ("Wakacje", "Przyjemności", "Wakacje", 85, 1020, "2027-12-01"),
    ("Prezenty i okazje", "Przyjemności", "Prezenty i okazje", 50, 600, "2027-12-01"),
    ("Odzież dorosłych", "Odzież i pielęgnacja", "Odzież dorosłych", 80, 960, "2027-12-31"),
]

# Istniejace rezerwy: ustaw miesieczna rate od stycznia (nazwa, rata zl)
EXISTING_RESERVE_RATES = [
    ("Serwis auta", 62),
    ("Ubezpieczenie Mieszkania", 120),
    ("Woda Listopad - Styczeń", 140),
]

ARCHIVE_RESERVES = ["Niedopłata prądu", "Woda kwartał"]

NEW_RULES = [
    ("BIEDRONKA → Zakupy spożywcze", "BIEDRONKA", "Jedzenie", "Zakupy spożywcze"),
    ("ALDI → Zakupy spożywcze", "ALDI", "Jedzenie", "Zakupy spożywcze"),
    ("ZWIFT → Sport i aktywność", "ZWIFT", "Zdrowie", "Sport i aktywność"),
]

log = []


def note(msg):
    log.append(msg)
    print(" -", msg)


def cat_id(db, parent_name, name):
    if parent_name is None:
        row = db.execute(
            "SELECT id FROM budget_categories_v2 WHERE parent_id IS NULL AND name=?", (name,)
        ).fetchone()
    else:
        row = db.execute(
            """SELECT c.id FROM budget_categories_v2 c
               JOIN budget_categories_v2 p ON p.id=c.parent_id
               WHERE p.name=? AND c.name=?""",
            (parent_name, name),
        ).fetchone()
    return row[0] if row else None


def ensure_main(db, name, icon, sort_order):
    cid = cat_id(db, None, name)
    if cid:
        return cid
    cur = db.execute(
        "INSERT INTO budget_categories_v2(name,icon,sort_order) VALUES(?,?,?)",
        (name, icon, sort_order),
    )
    note(f"utworzono kategorie glowna: {name}")
    return cur.lastrowid


def ensure_sub(db, parent_name, name):
    cid = cat_id(db, parent_name, name)
    if cid:
        return cid
    parent = cat_id(db, None, parent_name)
    icon = db.execute("SELECT icon FROM budget_categories_v2 WHERE id=?", (parent,)).fetchone()[0]
    order = db.execute("SELECT COALESCE(MAX(sort_order),0)+1 FROM budget_categories_v2").fetchone()[0]
    cur = db.execute(
        "INSERT INTO budget_categories_v2(name,icon,sort_order,parent_id) VALUES(?,?,?,?)",
        (name, icon, order, parent),
    )
    note(f"utworzono podkategorie: {parent_name} > {name}")
    return cur.lastrowid


def rename_main(db, old, new):
    cid = cat_id(db, None, old)
    if cid and not cat_id(db, None, new):
        db.execute("UPDATE budget_categories_v2 SET name=?,version=version+1 WHERE id=?", (new, cid))
        note(f"przemianowano glowna: {old} -> {new}")
    return cat_id(db, None, new)


def move_sub(db, old_parent, name, new_parent, new_name=None):
    """Przenosi podkategorie pod inna glowna (i opcjonalnie przemianowuje). ID bez zmian."""
    new_name = new_name or name
    if cat_id(db, new_parent, new_name):
        return cat_id(db, new_parent, new_name)
    cid = cat_id(db, old_parent, name)
    if not cid:
        raise SystemExit(f"Brak podkategorii {old_parent} > {name} - baza inna niz oczekiwana, STOP")
    parent = cat_id(db, None, new_parent)
    icon = db.execute("SELECT icon FROM budget_categories_v2 WHERE id=?", (parent,)).fetchone()[0]
    db.execute(
        "UPDATE budget_categories_v2 SET parent_id=?,name=?,icon=?,version=version+1 WHERE id=?",
        (parent, new_name, icon, cid),
    )
    note(f"przeniesiono: {old_parent} > {name} -> {new_parent} > {new_name}")
    return cid


def rename_sub(db, parent, old, new):
    if cat_id(db, parent, new):
        return cat_id(db, parent, new)
    cid = cat_id(db, parent, old)
    if cid:
        db.execute("UPDATE budget_categories_v2 SET name=?,version=version+1 WHERE id=?", (new, cid))
        note(f"przemianowano: {parent} > {old} -> {new}")
    return cat_id(db, parent, new)


def totals(db):
    return db.execute(
        """SELECT COUNT(*), COALESCE(SUM(amount_cents),0) FROM budget_entries_v2"""
    ).fetchone(), db.execute(
        """SELECT COUNT(*), COALESCE(SUM(amount_cents),0) FROM budget_entry_lines_v2"""
    ).fetchone()


def migrate(db, move_hotel):
    # 1. Kategorie glowne
    ensure_main(db, "Dom", "House", 0)
    rename_main(db, "Rachunki i raty", "Kredyt i raty")
    rename_main(db, "Dzieci i edukacja", "Dzieci")
    rename_main(db, "Pozostałe", "Nieprzewidziane")
    rename_main(db, "Zakupy do domu", "Dom (2026)")  # tylko jesli Dom juz utworzony wyzej

    # 2. Przeniesienia podkategorii
    for name in ["Czynsz", "Prąd", "Gaz", "Woda", "Telefon i internet", "Ubezpieczenie mieszkania"]:
        move_sub(db, "Kredyt i raty", name, "Dom")
    move_sub(db, "Dom (2026)", "Chemia i środki czystości", "Dom")
    move_sub(db, "Odzież i pielęgnacja", "Odzież dzieci", "Dzieci")
    move_sub(db, "Dzieci", "Logopeda", "Zdrowie")
    move_sub(db, "Nieprzewidziane", "Prezenty na święta", "Przyjemności", "Prezenty i okazje")
    rename_sub(db, "Transport", "Utrzymanie auta", "Serwis i utrzymanie")
    rename_sub(db, "Odzież i pielęgnacja", "Odzież nasza", "Odzież dorosłych (2026)")
    rename_sub(db, "Jedzenie", "Owoce", "Owoce (2026)")
    rename_sub(db, "Jedzenie", "Warzywa", "Warzywa (2026)")

    # 3. Brakujace podkategorie
    ensure_sub(db, "Dom", "Naprawy i wyposażenie")
    ensure_sub(db, "Dzieci", "Przedszkole")
    ensure_sub(db, "Transport", "Ubezpieczenie auta")
    ensure_sub(db, "Zdrowie", "Wizyty dorosłych")
    ensure_sub(db, "Przyjemności", "Wakacje")

    # 4. Kolejnosc kategorii glownych
    for i, name in enumerate(
        ["Dom", "Kredyt i raty", "Jedzenie", "Dzieci", "Transport", "Zdrowie",
         "Przyjemności", "Odzież i pielęgnacja", "Nieprzewidziane", "Dom (2026)"]
    ):
        cid = cat_id(db, None, name)
        if cid:
            db.execute("UPDATE budget_categories_v2 SET sort_order=? WHERE id=?", (i, cid))

    # 5. Rachunki cykliczne: przepiecie dwoch grup + aktywacja ENEA 250 zl
    przedszkole = cat_id(db, "Dzieci", "Przedszkole")
    n = db.execute(
        "UPDATE budget_bills_v2 SET category_id=?,version=version+1 WHERE title IN ('Opłata przedszkole','Koperta przedszkole') AND category_id<>?",
        (przedszkole, przedszkole),
    ).rowcount
    if n:
        note(f"przepieto rachunki przedszkola na Dzieci > Przedszkole ({n})")
    ub_auto = cat_id(db, "Transport", "Ubezpieczenie auta")
    n = db.execute(
        "UPDATE budget_bills_v2 SET category_id=?,version=version+1 WHERE title='Ubezpieczenie Auta' AND category_id<>?",
        (ub_auto, ub_auto),
    ).rowcount
    if n:
        note("przepieto rachunek Ubezpieczenie Auta na Transport > Ubezpieczenie auta")
    n = db.execute(
        "UPDATE budget_bills_v2 SET active=1,amount_cents=25000,start_month=?,version=version+1 WHERE title='ENEA - Prąd' AND (active=0 OR amount_cents<>25000)",
        (START_MONTH,),
    ).rowcount
    if n:
        note("aktywowano rachunek ENEA - Prąd 250 zl od 2027-01")

    # 6. Rezerwy istniejace: miesieczne raty + flaga kosztu; archiwizacja rozliczonych
    for name, rate in EXISTING_RESERVE_RATES:
        n = db.execute(
            """UPDATE budget_reserves SET monthly_amount_cents=?,monthly_start_month=?,
               funding_counts_as_cost=1,version=version+1,updated_at=?
               WHERE name=? AND is_archived=0 AND (monthly_amount_cents IS NULL OR monthly_amount_cents<>?)""",
            (rate * 100, START_MONTH, NOW, name, rate * 100),
        ).rowcount
        if n:
            note(f"rezerwa {name}: rata {rate} zl/mies. od {START_MONTH}")
    for name in ARCHIVE_RESERVES:
        n = db.execute(
            "UPDATE budget_reserves SET is_archived=1,version=version+1,updated_at=? WHERE name=? AND is_archived=0",
            (NOW, name),
        ).rowcount
        if n:
            note(f"zarchiwizowano rozliczona rezerwe: {name}")

    # 7. Nowe rezerwy roczne
    account_id = db.execute(
        "SELECT account_id FROM budget_reserves WHERE name='Serwis auta'"
    ).fetchone()[0]
    for name, parent, sub, rate, target, due in NEW_RESERVES:
        if db.execute("SELECT 1 FROM budget_reserves WHERE name=? AND is_archived=0", (name,)).fetchone():
            continue
        cid = cat_id(db, parent, sub)
        payload = json.dumps(
            {"account_id": account_id, "due_date": due, "frequency": "YEARLY",
             "name": name, "notes": "", "target_amount": target},
            ensure_ascii=False,
        )
        db.execute(
            """INSERT INTO budget_reserves
               (name,notes,account_id,target_cents,start_date,due_date,anniversary,frequency,
                request_id,request_payload,created_at,updated_at,category_id,
                monthly_amount_cents,monthly_start_month,open_ended,funding_counts_as_cost)
               VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,1)""",
            (name, "", account_id, target * 100, "2027-01-01", due, due, "YEARLY",
             str(uuid.uuid4()), payload, NOW, NOW, cid, rate * 100, START_MONTH),
        )
        note(f"utworzono rezerwe: {name} {rate} zl/mies., cel {target} zl do {due}")

    # 8. Reguly importu
    for rule_name, pattern, parent, sub in NEW_RULES:
        if db.execute("SELECT 1 FROM budget_category_rules WHERE pattern=?", (pattern,)).fetchone():
            continue
        cid = cat_id(db, parent, sub)
        payload = json.dumps(
            {"category_id": cid, "name": rule_name, "pattern": pattern}, ensure_ascii=False
        )
        db.execute(
            """INSERT INTO budget_category_rules
               (name,pattern,match_field,match_type,category_id,request_id,request_payload,created_at,updated_at)
               VALUES(?,?,'ANY','CONTAINS',?,?,?,?,?)""",
            (rule_name, pattern, cid, str(uuid.uuid4()), payload, NOW, NOW),
        )
        note(f"dodano regule importu: {rule_name}")

    # 9. Plany: usun reczne plany na 2027-01 (zastapia je plany domyslne + rezerwy),
    #    ustaw plany domyslne od 2027-01 dla kategorii bez rezerwy.
    n = db.execute("DELETE FROM budget_plans_v2 WHERE month=?", (START_MONTH,)).rowcount
    if n:
        note(f"usunieto reczne plany na {START_MONTH} ({n} wierszy) - zastapione planem domyslnym")
    for parent, sub, amount, is_reserve in PLAN:
        cid = cat_id(db, parent, sub)
        if cid is None:
            raise SystemExit(f"Brak kategorii {parent} > {sub} po migracji, STOP")
        if is_reserve:
            db.execute(
                "DELETE FROM budget_default_plans WHERE category_id=? AND start_month>=?",
                (cid, START_MONTH),
            )
            continue
        db.execute(
            """INSERT INTO budget_default_plans(category_id,start_month,amount_cents) VALUES(?,?,?)
               ON CONFLICT(category_id,start_month) DO UPDATE SET amount_cents=excluded.amount_cents,version=version+1""",
            (cid, START_MONTH, amount * 100),
        )
    note(f"ustawiono plany domyslne od {START_MONTH}: suma planu {sum(p[2] for p in PLAN)} zl/mies. "
         f"(w tym rezerwy {sum(p[2] for p in PLAN if p[3])} zl)")

    # 10. Opcjonalnie: hotel na Wakacje
    if move_hotel:
        wakacje = cat_id(db, "Przyjemności", "Wakacje")
        n = db.execute(
            """UPDATE budget_entry_lines_v2 SET category_id=?
               WHERE entry_id IN (SELECT id FROM budget_entries_v2 WHERE description='Hotel wakacje')""",
            (wakacje,),
        ).rowcount
        if n:
            note(f"przepieto wpis Hotel wakacje na Przyjemnosci > Wakacje ({n})")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("db", help="sciezka do portfolio.db")
    ap.add_argument("--apply", action="store_true", help="wykonaj (bez tego tylko dry-run)")
    ap.add_argument("--move-hotel", action="store_true", help="przepnij historyczny wpis hotelu na Wakacje")
    args = ap.parse_args()

    path = Path(args.db)
    if not path.exists():
        sys.exit(f"Nie ma pliku: {path}")

    db = sqlite3.connect(path)
    try:
        before = totals(db)
        print(f"Baza: {path}  tryb: {'APPLY' if args.apply else 'DRY-RUN (nic nie zapisuje)'}")
        if args.apply:
            backup = path.with_name(
                f"{path.stem}-backup-przed-migracja-{datetime.now():%Y%m%d-%H%M%S}{path.suffix}"
            )
            shutil.copy2(path, backup)
            print(f"Backup: {backup}")
        db.execute("BEGIN IMMEDIATE")
        migrate(db, args.move_hotel)
        after = totals(db)
        if before != after:
            db.rollback()
            sys.exit(f"STOP: sumy wpisow zmienily sie {before} -> {after}, wycofano wszystko")
        integrity = db.execute("PRAGMA integrity_check").fetchone()[0]
        if integrity != "ok":
            db.rollback()
            sys.exit(f"STOP: integrity_check = {integrity}, wycofano wszystko")
        print(f"Weryfikacja: wpisy bez zmian {before[0]}, linie bez zmian {before[1]}, integrity ok")
        if args.apply:
            db.commit()
            print("GOTOWE. Uruchom aplikacje i sprawdz Budzet na styczen 2027.")
        else:
            db.rollback()
            print("Dry-run zakonczony, baza nietknieta. Wykonanie: dodaj --apply")
    finally:
        db.close()


if __name__ == "__main__":
    main()
