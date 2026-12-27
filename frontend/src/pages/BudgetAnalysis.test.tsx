import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import BudgetAnalysis from './BudgetAnalysis';
import { analysisApi, type BudgetAnalysis as AnalysisData } from '../api_analysis';

vi.mock('../api_analysis', () => ({ analysisApi: { get: vi.fn() } }));
vi.mock('recharts', () => ({
  ResponsiveContainer: ({ children }: { children: React.ReactNode }) => <div role="img" aria-label="Wykres 12 miesięcy">{children}</div>,
  ComposedChart: ({ children }: { children: React.ReactNode }) => <div>{children}</div>,
  Bar: () => null, Line: () => null, CartesianGrid: () => null,
  XAxis: () => null, YAxis: () => null, Tooltip: () => null, Legend: () => null,
}));

const month = (name: string, cost: number) => ({
  month: name, has_data: true, income: 8000, cash_spent: cost - 120,
  month_cost: cost, balance: 8000 - cost, savings_rate: (8000 - cost) / 8000,
  plan: 7123, plan_accuracy: cost / 7123, annual_paid: 998,
});
const data = (): AnalysisData => ({
  period: 'quarter', anchor: '2026-12', months: ['2026-10', '2026-11', '2026-12'],
  series: [month('2026-10', 1000), month('2026-11', 1100), month('2026-12', 1420)],
  chart: [month('2026-12', 1420)].map(row => ({ ...row, month_cost_avg3: 1173.33, balance_avg3: 6826.67 })),
  summary: { income: 24000, cash_spent: 3400, month_cost: 3520, month_cost_avg: 1173.33,
    balance: 20480, savings_rate: 0.8533, plan: 21369, plan_accuracy: 0.1647, annual_paid: 998 },
  waterfall: { month: '2026-12', income: 8000, cash_spent: 1300, reserve_contributions: 120,
    reserve_settled: 0, reserve_released: 0, month_cost: 1420, balance: 6580, annual_paid: 998 },
  categories: [{ id: 1, name: 'Jedzenie', values: [1000, 1100, 1300], total: 3400,
    average: 1133.33, share: 0.9659, selected_cost: 1300, selected_plan: 1200,
    median3: 1000, deviation: 300 }],
});

beforeEach(() => {
  vi.resetAllMocks();
  vi.mocked(analysisApi.get).mockResolvedValue(data());
});

describe('Budget analysis', () => {
  it('shows summary, waterfall, heatmap and category deviation', async () => {
    render(<MemoryRouter initialEntries={['/budget/analysis?period=quarter&month=2026-12']}><BudgetAnalysis /></MemoryRouter>);
    await screen.findByRole('heading', { name: 'Analiza' });
    await waitFor(() => expect(analysisApi.get).toHaveBeenCalledWith('quarter', '2026-12'));
    expect(await screen.findByText('Saldo okresu')).toBeTruthy();
    expect(screen.getByText(/Wodospad/)).toBeTruthy();
    expect(screen.getByText('Wydatki roczne (poza kosztem)')).toBeTruthy();
    expect(screen.getAllByText('Jedzenie').length).toBeGreaterThanOrEqual(2);
    expect(screen.getByText('Mediana 3 mies.')).toBeTruthy();
  });

  it('switches the period and refetches', async () => {
    render(<MemoryRouter initialEntries={['/budget/analysis?month=2026-12']}><BudgetAnalysis /></MemoryRouter>);
    await screen.findByText('Saldo okresu');
    fireEvent.click(screen.getByRole('button', { name: 'Rok' }));
    await waitFor(() => expect(analysisApi.get).toHaveBeenLastCalledWith('year', '2026-12'));
  });
});
