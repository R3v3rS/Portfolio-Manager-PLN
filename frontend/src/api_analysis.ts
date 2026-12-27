import { createApiClient } from './apiConfig';

export type AnalysisPeriod = 'month' | 'quarter' | 'year' | '12m';

export interface AnalysisMonth {
  month: string; has_data: boolean; income: number; cash_spent: number;
  month_cost: number; balance: number; savings_rate: number | null;
  plan: number; plan_accuracy: number | null; annual_paid: number;
}

export interface AnalysisChartMonth extends AnalysisMonth {
  month_cost_avg3: number; balance_avg3: number;
}

export interface AnalysisCategory {
  id: number; name: string; values: number[]; total: number; average: number;
  share: number | null; selected_cost: number; selected_plan: number;
  median3: number; deviation: number;
}

export interface BudgetAnalysis {
  period: AnalysisPeriod; anchor: string; months: string[];
  series: AnalysisMonth[]; chart: AnalysisChartMonth[];
  summary: {
    income: number; cash_spent: number; month_cost: number; month_cost_avg: number;
    balance: number; savings_rate: number | null; plan: number;
    plan_accuracy: number | null; annual_paid: number;
  };
  waterfall: {
    month: string; income: number; cash_spent: number;
    reserve_contributions: number; reserve_settled: number;
    reserve_released: number; month_cost: number; balance: number;
    annual_paid: number;
  };
  categories: AnalysisCategory[];
}

const client = createApiClient('/budget/analysis');

export const analysisApi = {
  get: (period: AnalysisPeriod, anchor: string) =>
    client.get<BudgetAnalysis>(`?period=${period}&anchor=${anchor}`),
};
