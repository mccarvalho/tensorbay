// AE, AM and referral partners that can be named on a deal: id -> name.
import { useMemo } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from './api';

export interface Person { id: string; name: string; type: 'AE' | 'AM' | 'FINDER' }

export function usePeople() {
  const q = useQuery({ queryKey: ['sales-people'], queryFn: () => api.get<Person[]>('/v1/sales/people'), staleTime: 60_000 });
  const name = useMemo(() => {
    const m = new Map((q.data ?? []).map((p) => [p.id, p.name]));
    return (id?: string | null) => (id ? m.get(id) ?? '—' : '—');
  }, [q.data]);
  return { people: q.data ?? [], name };
}

export const PAYMENT_LABEL: Record<string, string> = { UNPAID: 'Unpaid', PARTIAL: 'Partially paid', PAID: 'Paid' };
