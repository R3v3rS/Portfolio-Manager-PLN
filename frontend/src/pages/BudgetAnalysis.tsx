import { useCallback, useEffect, useRef, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { Bar, CartesianGrid, ComposedChart, Legend, Line, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { RefreshCw } from 'lucide-react';
import BudgetNavigation from '../components/budget/BudgetNavigation';
import { planningMoney as money, planningToday } from '../components/budget/planningHelpers';
import { analysisApi, type AnalysisPeriod, type BudgetAnalysis as AnalysisData } from '../api_analysis';
import { extractErrorMessageFromUnknown } from '../http/response';
import '../components/budget/budgetWorkspace.css';
import '../components/budget/budgetReserves.css';
import '../components/budget/budgetAnalysis.css';

const PERIODS: { id: AnalysisPeriod; name: string }[] = [
  { id: 'month', name: 'Miesiąc' },
  { id: 'quarter', name: 'Kwartał' },
  { id: 'year', name: 'Rok' },
  { id: '12m', name: '12 miesięcy' },
];
const monthName = (month: string) =>
  new Date(month + '-15T12:00:00').toLocaleDateString('pl-PL', { month: 'short', year: '2-digit' });
const percent = (value: number | null) =>
  value === null ? '—' : `${(value * 100).toLocaleString('pl-PL', { maximumFractionDigits: 1 })}%`;

export default function BudgetAnalysis() {
  const [params, setParams] = useSearchParams();
  const periodParam = params.get('period');
  const [period, setPeriod] = useState<AnalysisPeriod>(
    PERIODS.some(p => p.id === periodParam) ? periodParam as AnalysisPeriod : 'month');
  const monthParam = params.get('month');
  const [anchor, setAnchor] = useState(
    /^\d{4}-(0[1-9]|1[0-2])$/.test(monthParam ?? '') ? monthParam! : planningToday().slice(0, 7));
  const [data, setData] = useState<AnalysisData | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const mounted = useRef(true);
  const loadVersion = useRef(0);

  const reload = useCallback(async () => {
    const version = ++loadVersion.current;
    setLoading(true); setError('');
    try {
      const result = await analysisApi.get(period, anchor);
      if (mounted.current && version === loadVersion.current) setData(result);
    } catch (err) {
      if (mounted.current && version === loadVersion.current)
        setError(extractErrorMessageFromUnknown(err));
    } finally {
      if (mounted.current && version === loadVersion.current) setLoading(false);
    }
  }, [period, anchor]);
  useEffect(() => { mounted.current = true; void reload(); return () => { mounted.current = false; loadVersion.current += 1; }; }, [reload]);

  const select = (nextPeriod: AnalysisPeriod, nextAnchor: string) => {
    const next = new URLSearchParams(params);
    next.set('period', nextPeriod); next.set('month', nextAnchor);
    setParams(next); setPeriod(nextPeriod); setAnchor(nextAnchor);
  };

  const summary = data?.summary;
  const waterfall = data?.waterfall;
  const hasData = data?.series.some(row => row.has_data);
  const waterfallRows = waterfall ? [
    { name: 'Dochody', value: waterfall.income, kind: 'income' },
    { name: 'Wydatki z konta', value: -waterfall.cash_spent, kind: 'cost' },
    { name: 'Wpłaty na rezerwy', value: -waterfall.reserve_contributions, kind: 'cost' },
    { name: 'Rozliczone z rezerw', value: waterfall.reserve_settled, kind: 'relief' },
    { name: 'Zwolnione rezerwy', value: waterfall.reserve_released, kind: 'relief' },
    { name: 'Koszt miesiąca', value: -waterfall.month_cost, kind: 'total' },
    { name: 'Saldo miesiąca', value: waterfall.balance, kind: 'total' },
    { name: 'Wydatki roczne (poza kosztem)', value: -waterfall.annual_paid, kind: 'annual' },
  ] : [];
  const waterfallMax = Math.max(1, ...waterfallRows.map(row => Math.abs(row.value)));

  return <div className="page-stack budget-page br-page">
    <header className="br-heading"><div><p className="page-eyebrow">Porównania miesięczne i roczne</p><h1>Analiza</h1><p>Dochody, koszt miesiąca i kategorie w czasie — na tej samej definicji kosztu co budżet: odkładanie na rezerwę jest kosztem miesiąca wpłaty, płatność z rezerwy nie obciąża miesiąca płatności.</p></div></header>
    <BudgetNavigation active="analysis" month={anchor} onMonth={value => select(period, value)} />

    {error && <div role="alert" className="budget-feedback is-error">{error}<button className="budget-button-secondary" onClick={() => void reload()} disabled={loading}>Spróbuj ponownie</button></div>}
    <div className="br-toolbar ba-toolbar">
      <div className="ba-periods" role="group" aria-label="Okres analizy">
        {PERIODS.map(item => <button key={item.id} type="button" aria-pressed={period === item.id}
          className={period === item.id ? 'is-active' : ''} onClick={() => select(item.id, anchor)}>{item.name}</button>)}
      </div>
      <button className="budget-icon-button" aria-label="Odśwież analizę" disabled={loading} onClick={() => void reload()}><RefreshCw size={17} /></button>
    </div>

    {!data && loading ? <p className="br-panel" role="status">Ładowanie analizy…</p> : data && summary && waterfall && <>
      {!hasData && <p className="br-panel" role="status">Brak danych w wybranym okresie. Wybierz inny miesiąc albo okres.</p>}
      <section aria-label="Podsumowanie okresu" className="br-stats">
        <article><span>Dochody</span><strong>{money(summary.income)}</strong><small>{data.months.length === 1 ? monthName(data.months[0]) : `${monthName(data.months[0])} – ${monthName(data.months[data.months.length - 1])}`}</small></article>
        <article><span>Koszt miesiąca</span><strong>{money(summary.month_cost)}</strong><small>średnio {money(summary.month_cost_avg)} / mies.</small></article>
        <article className="br-stat-main"><span>Saldo okresu</span><strong>{money(summary.balance)}</strong><small>stopa oszczędności {percent(summary.savings_rate)}</small></article>
        <article><span>Trafność planu</span><strong>{percent(summary.plan_accuracy)}</strong><small>plan {money(summary.plan)} · wydatki roczne poza kosztem {money(summary.annual_paid)}</small></article>
      </section>

      <section aria-label="Dochody i koszt miesiąca w czasie" className="br-panel ba-panel">
        <h2>12 miesięcy: dochody vs koszt miesiąca</h2>
        <ResponsiveContainer width="100%" height={280}>
          <ComposedChart data={data.chart.map(row => ({ ...row, label: monthName(row.month) }))}>
            <CartesianGrid strokeDasharray="3 3" />
            <XAxis dataKey="label" />
            <YAxis tickFormatter={(value: number) => `${Math.round(value / 1000)}k`} />
            <Tooltip formatter={(value) => money(Number(value ?? 0))} />
            <Legend />
            <Bar dataKey="income" name="Dochody" fill="#34d399" />
            <Bar dataKey="month_cost" name="Koszt miesiąca" fill="#f87171" />
            <Line type="monotone" dataKey="month_cost_avg3" name="Koszt, średnia 3 mies." stroke="#9aa3ad" dot={false} />
            <Line type="monotone" dataKey="balance" name="Saldo" stroke="#b1a1f5" dot={false} />
          </ComposedChart>
        </ResponsiveContainer>
      </section>

      <section aria-label="Wodospad miesiąca" className="br-panel ba-panel">
        <h2>Wodospad: {monthName(waterfall.month)}</h2>
        <div className="ba-waterfall">
          {waterfallRows.map(row => <div key={row.name} className={`ba-waterfall-row is-${row.kind}`}>
            <span>{row.name}</span>
            <div className="ba-waterfall-track"><div style={{ width: `${Math.abs(row.value) / waterfallMax * 100}%` }} /></div>
            <strong>{money(row.value)}</strong>
          </div>)}
        </div>
      </section>

      <section aria-label="Kategorie w czasie" className="br-panel ba-panel">
        <h2>Kategorie główne × miesiące</h2>
        <div className="ba-scroll"><table className="ba-table ba-heatmap">
          <thead><tr><th>Kategoria</th>{data.months.map(month => <th key={month}>{monthName(month)}</th>)}<th>Suma</th><th>Średnia</th><th>Udział</th></tr></thead>
          <tbody>{data.categories.map(category => {
            const max = Math.max(1, ...category.values.map(value => Math.abs(value)));
            return <tr key={category.id}><th>{category.name}</th>
              {category.values.map((value, index) => <td key={data.months[index]}
                style={{ backgroundColor: `rgba(248, 113, 113, ${Math.abs(value) / max * 0.45})` }}>{money(value)}</td>)}
              <td>{money(category.total)}</td><td>{money(category.average)}</td><td>{percent(category.share)}</td></tr>;
          })}</tbody>
        </table></div>
      </section>

      <section aria-label="Kategorie wybranego miesiąca" className="br-panel ba-panel">
        <h2>{monthName(anchor)}: plan, koszt i mediana 3 mies.</h2>
        <div className="ba-scroll"><table className="ba-table">
          <thead><tr><th>Kategoria</th><th>Plan</th><th>Koszt</th><th>Mediana 3 mies.</th><th>Odchylenie</th></tr></thead>
          <tbody>{data.categories.map(category => <tr key={category.id}><th>{category.name}</th>
            <td>{money(category.selected_plan)}</td><td>{money(category.selected_cost)}</td>
            <td>{money(category.median3)}</td>
            <td className={category.deviation > 0 ? 'ba-over' : 'ba-under'}>{money(category.deviation)}</td></tr>)}
          </tbody>
        </table></div>
      </section>
    </>}
  </div>;
}
