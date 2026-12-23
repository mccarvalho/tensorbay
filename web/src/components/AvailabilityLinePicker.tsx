// Which availability line a signed deal takes its GPUs from. Lines of the deal's GPU model, best fit first.
import { useEffect, type ReactElement } from 'react';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api';

export interface LineOption {
  id: string; gpu_model: string; cooling: string | null; site: string; available_from: string | null;
  available_qty: number; quantity_unit: 'GPUS' | 'RACKS'; needed: number; fits: boolean; current: boolean;
}

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
function when(d: string | null): string {
  if (!d) return 'immediate';
  const [y, m] = d.split('-');
  return `${MONTHS[Number(m) - 1]} ${y}`;
}
export function lineLabel(o: LineOption): string {
  const unit = o.quantity_unit === 'RACKS' ? 'racks' : 'GPUs';
  return `${o.gpu_model}${o.cooling ? ` ${o.cooling.toLowerCase()}` : ''} · ${o.site} · ${when(o.available_from)} · ${o.available_qty} ${unit} free${o.fits ? '' : ' (not enough)'}`;
}

interface Props { opportunityId: string; value: string | null; onChange: (id: string | null) => void; id?: string; autoPick?: boolean; label?: string }

export default function AvailabilityLinePicker({ opportunityId, value, onChange, id = 'opp_line', autoPick = true, label = 'Availability line (where these GPUs come from)' }: Props): ReactElement {
  const q = useQuery({
    queryKey: ['availability-options', opportunityId],
    queryFn: () => api.get<LineOption[]>(`/v1/sales/opportunities/${opportunityId}/availability-options`),
  });
  const opts = q.data ?? [];
  // Suggest the line the deal already holds, else the first one that fits.
  useEffect(() => {
    if (!autoPick || value || !opts.length) return;
    const pick = opts.find((o) => o.current) ?? opts.find((o) => o.fits);
    if (pick) onChange(pick.id);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [q.data]);
  const sel = opts.find((o) => o.id === value);
  return (
    <div>
      <label className="label" htmlFor={id}>{label}</label>
      <select id={id} className="input" value={value ?? ''} onChange={(e) => onChange(e.target.value || null)} data-testid="line-picker">
        <option value="">{q.isLoading ? 'Loading…' : opts.length ? 'Choose a line' : 'No line for this GPU model'}</option>
        {opts.map((o) => <option key={o.id} value={o.id}>{lineLabel(o)}</option>)}
      </select>
      {sel && !sel.fits && <p className="mt-1 text-xs text-flamingo">This line has {sel.available_qty} and the deal needs {sel.needed}. Add capacity to the list or choose another line.</p>}
      {!q.isLoading && !opts.length && <p className="mt-1 text-xs text-flamingo">Add a line for this GPU model to the availability list first (Supply Chain &gt; Deployments or Capacity).</p>}
    </div>
  );
}
