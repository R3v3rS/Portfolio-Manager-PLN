import { createApiClient } from './apiConfig';

export type AnnualStatus = 'PLANNED' | 'DONE' | 'CANCELLED';

export interface AnnualExpense {
  id: number; name: string; year: number; planned: number;
  category_id: number | null; category_name: string | null;
  account_id: number; account_name: string;
  due_date: string | null; status: AnnualStatus; notes: string;
  paid_date: string | null; paid_entry_id: number | null; version: number;
}

export interface AnnualPlan {
  name: string; notes: string; amount: number; year: number;
  account_id: number; category_id?: number | null; due_date?: string | null;
}

export interface AnnualWorkspace {
  year: number; as_of: string; years: number[]; items: AnnualExpense[];
  accounts: { id: number; name: string; balance: number; currency: string; account_type: string | null }[];
  categories: { id: number; name: string; selection_label?: string }[];
  totals: { planned: number; paid: number; remaining: number; count: number; done: number };
}

export interface AnnualPaymentInput {
  version: number; date?: string; amount?: number; account_id?: number; category_id?: number;
}

const client = createApiClient('/budget/annual');

export const annualApi = {
  get: (year?: number) => client.get<AnnualWorkspace>(year ? `?year=${year}` : ''),
  create: (plan: AnnualPlan, request_id: string) => client.post<{ id: number }>('', { ...plan, request_id }),
  update: (id: number, plan: AnnualPlan, version: number) => client.put<{ id: number }>(`/${id}`, { ...plan, version }),
  pay: (id: number, input: AnnualPaymentInput, request_id: string) =>
    client.post<{ id: number; entry_id: number }>(`/${id}/pay`, { ...input, request_id }),
  unpay: (id: number, version: number, request_id: string) =>
    client.post<{ id: number }>(`/${id}/unpay`, { version, request_id }),
  remove: (id: number, version: number) => client.delete<{ id: number }>(`/${id}`, { params: { version } }),
};
