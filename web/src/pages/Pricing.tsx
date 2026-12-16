// The rate card: list price per GPU-hour by platform, term and upfront share (orders of 32 servers or more).
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { hasPermission } from '../permissions';
import { useToast, errMessage } from '../components/toast';
import { ErrorState, SectionHeader, Spinner } from '../components/ui';
import { MIN_ORDER_GPUS, MIN_ORDER_SERVERS, type RateRow } from '../ratecard';

const PLATFORM: Record<string, string> = { B300: 'HGX B300', B200: 'HGX B200', GB300: 'GB300 NVL72', VR200: 'VR200 NVL72' };

export default function Pricing() {
  const qc = useQueryClient();
  const toast = useToast();
  const admin = hasPermission('user.admin');
  const q = useQuery({ queryKey: ['pricing', 'rate-card'], queryFn: () => api.get<RateRow[]>('/v1/pricing/rate-card') });
  const save = useMutation({
    mutationFn: ({ id, price }: { id: string; price: string }) => api.patch<RateRow>(`/v1/pricing/rate-card/${id}`, { price_per_gpu_hour: price }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['pricing', 'rate-card'] }); qc.invalidateQueries({ queryKey: ['capacity', 'availability'] }); toast.success('Price updated'); },
    onError: (e) => toast.error(errMessage(e, 'Could not update the price')),
  });
  if (q.isLoading) return <Spinner label="Loading prices…" />;
  if (q.isError) return <ErrorState error={q.error} />;
  const rows = q.data ?? [];
  const platforms = [...new Set(rows.map((r) => r.platform))];
  return (
    <div className="flex flex-col gap-6">
      <SectionHeader eyebrow="COMMERCIAL · PRICING" title="Rate card"
        description={`List price in US$ per GPU-hour, by term and upfront share. For orders of at least ${MIN_ORDER_SERVERS} servers (${MIN_ORDER_GPUS} GPUs); smaller orders need an administrator's approval.`} />
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {platforms.map((p) => (
          <div key={p} className="card p-4" data-testid={`rates-${p}`}>
            <h3 className="mb-2 text-lg text-white">{PLATFORM[p] ?? p}</h3>
            <table className="w-full text-sm">
              <thead><tr className="text-left text-xs text-grape-soft"><th className="py-1 font-normal">Term</th><th className="py-1 font-normal">Upfront</th><th className="py-1 text-right font-normal">US$ / GPU-hour</th></tr></thead>
              <tbody>
                {rows.filter((r) => r.platform === p).map((r) => (
                  <tr key={r.id} className="border-t border-white/5">
                    <td className="py-1.5">{r.term_months} months</td><td className="py-1.5">{Number(r.upfront_pct)}%</td>
                    <td className="py-1.5 text-right">{admin
                      ? <input type="number" min={0} step="0.01" className="input w-24 py-0.5 text-right text-sm" aria-label={`${PLATFORM[p] ?? p} ${r.term_months} months ${Number(r.upfront_pct)}%`}
                          defaultValue={Number(r.price_per_gpu_hour).toFixed(2)} onBlur={(e) => { if (e.target.value && Number(e.target.value) !== Number(r.price_per_gpu_hour)) save.mutate({ id: r.id, price: e.target.value }); }} />
                      : <span className="text-white">{Number(r.price_per_gpu_hour).toFixed(2)}</span>}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ))}
      </div>
      {!admin && <p className="text-xs text-grape-soft">Only administrators change prices.</p>}
    </div>
  );
}
