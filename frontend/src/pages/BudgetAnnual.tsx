import { useCallback, useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { CalendarRange, Check, Pencil, Plus, RefreshCw, RotateCcw, Trash2, Wallet, X } from 'lucide-react';
import BudgetNavigation from '../components/budget/BudgetNavigation';
import { useBudgetFormGuard, useBudgetMode } from '../components/budget/budgetMode';
import { annualApi, type AnnualExpense, type AnnualPlan, type AnnualWorkspace } from '../api_annual';
import { extractErrorMessageFromUnknown } from '../http/response';
import { planningMoney as money } from '../components/budget/planningHelpers';
import '../components/budget/budgetWorkspace.css';
import '../components/budget/budgetReserves.css';

const dayText = (day: string) => new Date(day + 'T12:00:00').toLocaleDateString('pl-PL', { day: 'numeric', month: 'short', year: 'numeric' });
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
type Editor = { kind: 'PLAN'; item: AnnualExpense | null } | { kind: 'PAY'; item: AnnualExpense };

export default function BudgetAnnual() {
  const [params, setParams] = useSearchParams();
  const yearParam = Number(params.get('year'));
  const [year, setYear] = useState(() => Number.isInteger(yearParam) && yearParam >= 2000 ? yearParam : new Date().getFullYear());
  const [data, setData] = useState<AnnualWorkspace | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [editor, setEditor] = useState<Editor | null>(null);
  const { management } = useBudgetMode();
  useEffect(() => { if (!management) setEditor(current => current?.kind === 'PLAN' ? null : current); }, [management]);
  const mounted = useRef(true);
  const loadVersion = useRef(0);
  const reload = useCallback(async () => {
    const version = ++loadVersion.current;
    setLoading(true); setError('');
    try { const result = await annualApi.get(year); if (mounted.current && version === loadVersion.current) setData(result); }
    catch (err) { if (mounted.current && version === loadVersion.current) setError(extractErrorMessageFromUnknown(err)); }
    finally { if (mounted.current && version === loadVersion.current) setLoading(false); }
  }, [year]);
  useEffect(() => { mounted.current = true; void reload(); return () => { mounted.current = false; loadVersion.current += 1; }; }, [reload]);
  const selectYear = (value: number) => { const next = new URLSearchParams(params); next.set('year', String(value)); setParams(next); setYear(value); };
  const saved = (message: string) => { setEditor(null); setNotice(message); void reload(); };
  const act = async (action: () => Promise<unknown>, message: string) => {
    setBusy(true); setError(''); setNotice('');
    try { await action(); setNotice(message); await reload(); }
    catch (err) { setError(extractErrorMessageFromUnknown(err)); }
    finally { setBusy(false); }
  };
  const items = data?.items ?? [];
  const years = data?.years ?? [year];
  return <div className="page-stack budget-page br-page">
    <header className="br-heading"><div><p className="page-eyebrow">Koszty poza planem miesiąca</p><h1>Wydatki roczne</h1><p>Wycieczka, ubezpieczenie auta czy przegląd — zaplanuj roczny koszt z własnym limitem, a jego zapłata nie zawyży kosztu miesiąca ani wykonania kategorii.</p></div><div className="br-actions">{management && <button className="budget-button-primary" onClick={() => { setNotice(''); setEditor({ kind: 'PLAN', item: null }); }} disabled={!data || !data.accounts.length || loading || busy || !!editor}><Plus size={17}/>Nowy wydatek roczny</button>}</div></header>
    <BudgetNavigation active="annual" current/>

    {notice && <div role="status" className="budget-feedback is-success">{notice}</div>}
    {error && <div role="alert" className="budget-feedback is-error">{error}<button className="budget-button-secondary" onClick={() => void reload()} disabled={loading}>Spróbuj ponownie</button></div>}
    {!data && loading ? <p className="br-panel" role="status">Ładowanie wydatków rocznych…</p> : data && <>
      <div className="br-toolbar">
        <label>Rok<select value={year} onChange={e => selectYear(Number(e.target.value))} disabled={loading || busy || !!editor}>{years.map(value => <option key={value} value={value}>{value}</option>)}</select></label>
        <button className="budget-icon-button" aria-label="Odśwież wydatki roczne" disabled={loading || busy || !!editor} onClick={() => void reload()}><RefreshCw size={17}/></button>
      </div>
      <section aria-label="Podsumowanie wydatków rocznych" className="br-stats">
        <article><span>Plan roczny</span><strong>{money(data.totals.planned)}</strong><small>Suma zaplanowanych kosztów w {data.year} roku</small></article>
        <article><span>Już zapłacone</span><strong>{money(data.totals.paid)}</strong><small>Wydatki rozliczone poza planem miesiąca</small></article>
        <article className="br-stat-main"><span>Pozostało w planie</span><strong>{money(data.totals.remaining)}</strong><small>Nierozliczone pozycje roczne</small></article>
        <article><span>Pozycje</span><strong>{data.totals.done} / {data.totals.count}</strong><small>Zapłacone z wszystkich</small></article>
      </section>
      <details className="br-reserve-method"><summary>Jak to działa?</summary><div className="br-explanation"><Wallet size={20}/><p>Wydatek roczny ma własny limit na rok. Jego zapłata tworzy zwykły wydatek na koncie, ale jest pomijany w „Wykonanych obciążeniach miesiąca" oraz w wykonaniu limitu kategorii — dzięki temu jednorazowy duży koszt nie zaburza miesięcznego planu.</p></div></details>
      {!data.accounts.length ? <section className="br-panel br-empty"><Wallet size={36}/><h2>Zacznij od konta budżetowego</h2><p>Dodaj konto z aktualnym saldem, aby móc zaplanować i rozliczyć wydatek roczny.</p><Link className="budget-button-primary" to="/budget">Dodaj konto w budżecie</Link></section>
        : items.length === 0 ? <section className="br-panel br-empty"><CalendarRange size={36}/><h2>Brak wydatków rocznych w {data.year} roku</h2><p>Zaplanuj ubezpieczenie auta, wycieczkę albo przegląd i rozlicz je tutaj, poza miesięcznym planem.</p>{management && <button className="budget-button-primary" onClick={() => setEditor({ kind: 'PLAN', item: null })} disabled={loading || !!editor}><Plus size={17}/>Dodaj pierwszy wydatek roczny</button>}</section>
        : <section className="br-grid" aria-label="Lista wydatków rocznych">{items.map(item => <AnnualCard key={item.id} item={item} management={management} disabled={loading || busy || !!editor}
            onEdit={() => setEditor({ kind: 'PLAN', item })}
            onPay={() => setEditor({ kind: 'PAY', item })}
            onUnpay={() => void act(() => annualApi.unpay(item.id, item.version, crypto.randomUUID()), 'Płatność cofnięta. Pozycja wróciła do planu.')}
            onRemove={() => { if (window.confirm(`Usunąć „${item.name}" z planu rocznego?`)) void act(() => annualApi.remove(item.id, item.version), 'Wydatek roczny usunięty.'); }}/>)}</section>}
    </>}
    {editor && data && <AnnualEditor key={`${editor.kind}-${editor.kind === 'PLAN' ? editor.item?.id ?? 'new' : editor.item.id}`} editor={editor} data={data} year={year} onCancel={() => setEditor(null)} onSaved={saved}/>}
  </div>;
}

function AnnualCard({ item, management, disabled, onEdit, onPay, onUnpay, onRemove }: {
  item: AnnualExpense; management: boolean; disabled: boolean;
  onEdit: () => void; onPay: () => void; onUnpay: () => void; onRemove: () => void;
}) {
  const done = item.status === 'DONE';
  return <article className={`br-card ${done ? 'is-settled' : ''}`}>
    <header><div><h3>{item.name}</h3><p>{item.category_name ?? 'Bez kategorii'}{item.due_date ? ` · termin ${dayText(item.due_date)}` : ''}</p></div><strong>{money(item.planned)}</strong></header>
    <div className="br-card-status"><span className={done ? 'is-done' : ''}>{done ? <><Check size={15}/>Zapłacone {item.paid_date ? dayText(item.paid_date) : ''}</> : 'Zaplanowane'}</span><small>Konto: {item.account_name}</small></div>
    {item.notes && <p className="br-card-note">{item.notes}</p>}
    <div className="br-card-actions">
      {!done && <button className="budget-button-primary" onClick={onPay} disabled={disabled}><Check size={16}/>Zapisz płatność</button>}
      {done && management && <button className="budget-button-secondary" onClick={onUnpay} disabled={disabled}><RotateCcw size={16}/>Cofnij płatność</button>}
      {!done && management && <><button className="budget-button-quiet" onClick={onEdit} disabled={disabled}><Pencil size={15}/>Edytuj</button><button className="budget-button-quiet" onClick={onRemove} disabled={disabled}><Trash2 size={15}/>Usuń</button></>}
    </div>
  </article>;
}

function AnnualEditor({ editor, data, year, onCancel: close, onSaved }: {
  editor: Editor; data: AnnualWorkspace; year: number;
  onCancel: () => void; onSaved: (message: string) => void;
}) {
  const item = editor.item, isPlan = editor.kind === 'PLAN';
  const [name, setName] = useState(item?.name ?? '');
  const [amount, setAmount] = useState(String(item?.planned ?? ''));
  const [planYear, setPlanYear] = useState(String(item?.year ?? year));
  const [accountId, setAccountId] = useState(String(item?.account_id ?? data.accounts[0]?.id ?? ''));
  const [categoryId, setCategoryId] = useState(String(item?.category_id ?? ''));
  const [dueDate, setDueDate] = useState(item?.due_date ?? '');
  const [day, setDay] = useState(today());
  const [notes, setNotes] = useState(item?.notes ?? '');
  const [busy, setBusy] = useState(false), [error, setError] = useState('');
  const [requestId] = useState(() => crypto.randomUUID());
  const firstField = useRef<HTMLInputElement>(null), dialog = useRef<HTMLElement>(null);
  const canClose = useBudgetFormGuard([name, amount, planYear, accountId, categoryId, dueDate, day, notes]);
  const onCancel = useCallback(() => { if (canClose()) close(); }, [canClose, close]);
  useEffect(() => { firstField.current?.focus(); }, []);
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape' && !busy) onCancel();
      if (event.key !== 'Tab' || !dialog.current) return;
      const controls = Array.from(dialog.current.querySelectorAll<HTMLElement>('button:not(:disabled),input:not(:disabled),select:not(:disabled),textarea:not(:disabled)'));
      const first = controls[0], last = controls[controls.length - 1];
      if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last?.focus(); }
      else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first?.focus(); }
    };
    document.addEventListener('keydown', onKey); return () => { document.removeEventListener('keydown', onKey); };
  }, [busy, onCancel]);
  const submit = async (event: React.FormEvent) => {
    event.preventDefault(); setBusy(true); setError('');
    try {
      if (isPlan) {
        const plan: AnnualPlan = { name, notes, amount: Number(amount), year: Number(planYear), account_id: Number(accountId), category_id: categoryId ? Number(categoryId) : null, due_date: dueDate || null };
        if (item) await annualApi.update(item.id, plan, item.version); else await annualApi.create(plan, requestId);
        onSaved(item ? 'Wydatek roczny zaktualizowany.' : 'Wydatek roczny dodany do planu.');
      } else {
        await annualApi.pay(item!.id, { version: item!.version, date: day, amount: Number(amount), account_id: Number(accountId), ...(categoryId ? { category_id: Number(categoryId) } : {}) }, requestId);
        onSaved('Płatność zapisana poza planem miesiąca.');
      }
    } catch (err) { setError(extractErrorMessageFromUnknown(err)); setBusy(false); }
  };
  return <div className="budget-modal-backdrop"><section ref={dialog} className="budget-modal br-modal" role="dialog" aria-modal="true" aria-labelledby="annual-editor-title"><div className="budget-modal-header"><div><p className="page-eyebrow">{isPlan ? 'Roczny koszt poza planem' : item?.name}</p><h2 id="annual-editor-title">{isPlan ? item ? 'Edytuj wydatek roczny' : 'Nowy wydatek roczny' : 'Zapisz płatność'}</h2></div><button className="budget-icon-button" aria-label="Zamknij formularz" onClick={onCancel} disabled={busy}><X size={18}/></button></div>
    {error && <p role="alert" className="br-warning">{error}</p>}
    <form onSubmit={submit}><fieldset disabled={busy}>
      {isPlan && <label>Nazwa<input ref={firstField} required maxLength={120} placeholder="np. Ubezpieczenie auta" value={name} onChange={e => setName(e.target.value)}/></label>}
      <div className="budget-form-grid">
        <label>{isPlan ? 'Przewidywany koszt w PLN' : 'Zapłacona kwota w PLN'}<input ref={isPlan ? undefined : firstField} type="number" min="0.01" step="0.01" max="999999999.99" required value={amount} onChange={e => setAmount(e.target.value)}/></label>
        {isPlan ? <label>Rok<input type="number" min="2000" max="2100" required value={planYear} onChange={e => setPlanYear(e.target.value)}/></label>
          : <label>Data płatności<input type="date" min={item?.year ? `${item.year}-01-01` : undefined} max={today()} required value={day} onChange={e => setDay(e.target.value)}/></label>}
      </div>
      <label>{isPlan ? 'Konto, z którego opłacisz' : 'Konto płatności'}<select required value={accountId} onChange={e => setAccountId(e.target.value)}>{data.accounts.map(a => <option key={a.id} value={a.id}>{a.name}</option>)}</select></label>
      <label>Kategoria<select value={categoryId} onChange={e => setCategoryId(e.target.value)}><option value="">{isPlan ? 'Wybierę przy płatności' : 'Nieprzypisane'}</option>{data.categories.map(c => <option key={c.id} value={c.id}>{c.selection_label ?? c.name}</option>)}</select></label>
      {isPlan && <label>Termin (opcjonalnie)<input type="date" min="2000-01-01" max="2100-12-31" value={dueDate} onChange={e => setDueDate(e.target.value)}/></label>}
      {isPlan && <label>Notatka (opcjonalnie)<textarea rows={2} maxLength={2000} value={notes} onChange={e => setNotes(e.target.value)}/></label>}
      <p className="br-form-help">{isPlan ? 'Zapisany wydatek roczny nie wchodzi w miesięczny plan ani w limit kategorii. Limit obejmuje cały rok.' : 'Powstanie wydatek na wybranym koncie, pominięty w koszcie miesiąca i w wykonaniu limitu kategorii. Datę można ustawić najpóźniej na dziś.'}</p>
      <div className="budget-form-actions"><button type="button" className="budget-button-quiet" onClick={onCancel} disabled={busy}>Anuluj</button><button className="budget-button-primary" type="submit" disabled={busy}>{busy ? 'Zapisywanie…' : isPlan ? item ? 'Zapisz zmiany' : 'Dodaj wydatek' : 'Zapisz płatność'}</button></div>
    </fieldset></form></section></div>;
}
