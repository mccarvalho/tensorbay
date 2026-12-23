// What sales can offer now and by month, per GPU model and site, with an optional price per GPU-hour.
// "Copy as text" gives the list in the format sent to customers (prices included where set).
import { useState, type FormEvent } from 'react';
import { Link } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { hasPermission } from '../permissions';
import { GPU_MODELS } from '../constants';
import { useToast, errMessage } from './toast';
import { DataTable, EmptyState, ErrorState, Modal, Spinner, type Column } from './ui';

export interface Offer {
  id: string; gpu_model: string; cooling: 'AIR' | 'LIQUID' | null; quantity_unit: 'GPUS' | 'RACKS'; site: string; supplier: string | null;
  available_from: string | null; total_qty: number | null; available_qty: number;
  price_per_gpu_hour: string | null; currency: string; notes: string | null; deployment_id?: string | null;
  min_price_per_gpu_hour?: string | null; max_price_per_gpu_hour?: string | null; datacenter_id?: string | null; datacenter_name?: string | null; address?: string | null;
  rates: Array<{ term_months: number; upfront_pct: string | number; price_per_gpu_hour: string | number }>;
}

/** "US$ 5.29 – 5.78" from the rate card, or the manual price when one is set; null = on request. */
export function priceText(o: Offer): string | null {
  if (o.price_per_gpu_hour != null) return `${o.currency === 'USD' ? 'US$' : o.currency} ${Number(o.price_per_gpu_hour).toFixed(2)}`;
  if (!o.rates?.length) return null;
  const v = o.rates.map((r) => Number(r.price_per_gpu_hour));
  const lo = Math.min(...v).toFixed(2), hi = Math.max(...v).toFixed(2);
  return lo === hi ? `US$ ${lo}` : `US$ ${lo} – ${hi}`;
}

export const n = (v: number) => v.toLocaleString('en-US');
export const unit = (o: Offer) => (o.quantity_unit === 'RACKS' ? 'racks' : 'GPUs');
export const when = (d: string | null) => {
  if (!d) return 'Immediate';
  const [y, m] = d.split('-');
  return new Date(Number(y), Number(m) - 1, 1).toLocaleDateString('en-US', { month: 'long', year: 'numeric' });
};
export const model = (o: Offer) => o.gpu_model + (o.cooling === 'AIR' ? ' · Air' : o.cooling === 'LIQUID' ? ' · Liquid' : '');

export async function copyAvailabilityText(toast: ReturnType<typeof useToast>) {
  try {
    const r = await api.get<{ text: string }>('/v1/capacity/availability/text');
    await navigator.clipboard.writeText(r.text);
    toast.success('List copied');
  } catch (e) { toast.error(errMessage(e, 'Could not copy the list')); }
}

export default function AvailabilityList() {
  const qc = useQueryClient();
  const toast = useToast();
  const canWrite = hasPermission('inventory.write');
  const [editing, setEditing] = useState<Offer | 'new' | null>(null);
  const list = useQuery({ queryKey: ['capacity', 'availability'], queryFn: () => api.get<Offer[]>('/v1/capacity/availability') });
  const refresh = () => { qc.invalidateQueries({ queryKey: ['capacity', 'availability'] }); };
  const del = useMutation({
    mutationFn: (id: string) => api.del<void>(`/v1/capacity/availability/${id}`),
    onSuccess: () => { refresh(); toast.success('Entry deleted'); },
    onError: (e) => toast.error(errMessage(e, 'Could not delete')),
  });
  const copy = () => copyAvailabilityText(toast);

  const cols: Array<Column<Offer>> = [
    { key: 'w', header: 'Available from', render: (o) => <span className={o.available_from ? '' : 'text-emerald-300'}>{when(o.available_from)}</span> },
    { key: 'm', header: 'GPU model', render: (o) => <span className="font-medium text-white">{model(o)}</span> },
    { key: 's', header: 'Site', render: (o) => (
      <div className="flex flex-col"><span>{o.site}</span>
        {(o.datacenter_name || o.address) && <span className="text-xs text-grape-soft" data-testid="line-address">{[o.datacenter_name, o.address].filter(Boolean).join(' · ')}</span>}</div>) },
    ...(hasPermission('supplier.read') ? [{ key: 'sup', header: 'Supplier', render: (o: Offer) => o.supplier ?? <span className="text-grape-soft">—</span> } as Column<Offer>] : []),
    { key: 't', header: 'Total', className: 'text-right', render: (o) => (o.total_qty != null ? `${n(o.total_qty)} ${unit(o)}` : '—') },
    { key: 'a', header: 'Available now', className: 'text-right', render: (o) => <span className="font-semibold text-cyan">{n(o.available_qty)} {unit(o)}</span> },
    { key: 'p', header: 'Price / GPU-hour', className: 'text-right', render: (o) => (
      <div className="flex flex-col items-end">
        <span>{priceText(o) ?? <span className="text-grape-soft">on request</span>}</span>
        {(o.min_price_per_gpu_hour != null || o.max_price_per_gpu_hour != null) && (
          <span className="text-xs text-grape-soft" data-testid="line-range">
            {o.min_price_per_gpu_hour != null ? `min ${Number(o.min_price_per_gpu_hour).toFixed(2)}` : ''}{o.min_price_per_gpu_hour != null && o.max_price_per_gpu_hour != null ? ' · ' : ''}{o.max_price_per_gpu_hour != null ? `max ${Number(o.max_price_per_gpu_hour).toFixed(2)}` : ''}
          </span>)}
      </div>) },
    ...(canWrite ? [{ key: 'x', header: '', className: 'text-right', render: (o: Offer) => o.deployment_id ? (
      <span className="flex justify-end gap-2">
        <button type="button" className="btn-ghost px-2.5 py-1 text-xs" title="Prices and address" onClick={() => setEditing(o)}>Prices</button>
        <Link to={`/deployments/${o.deployment_id}`} className="btn-ghost px-2.5 py-1 text-xs" title="This line follows a deployment">Deployment</Link>
      </span>
    ) : (
      <span className="flex justify-end gap-2">
        <button type="button" className="btn-ghost px-2.5 py-1 text-xs" onClick={() => setEditing(o)}>Edit</button>
        <button type="button" className="btn-ghost px-2.5 py-1 text-xs text-flamingo"
          onClick={() => { if (confirm(`Delete ${model(o)} at ${o.site}?`)) del.mutate(o.id); }}>Delete</button>
      </span>
    ) } as Column<Offer>] : []),
  ];

  return (
    <section className="flex flex-col gap-4" data-testid="availability-list">
      <div className="flex items-center justify-between">
        <span className="eyebrow">AVAILABILITY · WHAT WE CAN OFFER</span>
        <span className="flex gap-2">
          <button type="button" className="btn-ghost px-3 py-1.5 text-sm" onClick={copy}>Copy as text</button>
          {canWrite && <button type="button" className="btn-primary px-3 py-1.5 text-sm" onClick={() => setEditing('new')}>+ Add availability</button>}
        </span>
      </div>
      {list.isLoading ? <Spinner label="Loading availability…" /> : list.isError ? <ErrorState error={list.error} /> : (
        <DataTable columns={cols} rows={list.data ?? []} rowKey={(o) => o.id}
          empty={<EmptyState title="No availability listed" hint="Add the GPUs you can offer now and by month, with the site and the price." />} />
      )}
      {editing && <OfferModal offer={editing === 'new' ? null : editing} onClose={() => setEditing(null)}
        onSaved={() => { setEditing(null); refresh(); }} />}
    </section>
  );
}

function OfferModal({ offer, onClose, onSaved }: { offer: Offer | null; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const suppliers = useQuery({ queryKey: ['suppliers', 'lite'], queryFn: () => api.get<Array<{ id: string; name: string }>>('/v1/suppliers?limit=200') });
  const [f, setF] = useState({
    gpu_model: offer?.gpu_model ?? '', cooling: offer?.cooling ?? '', quantity_unit: offer?.quantity_unit ?? 'GPUS',
    site: offer?.site ?? '', supplier: offer?.supplier ?? '', month: offer?.available_from?.slice(0, 7) ?? '',
    total_qty: offer?.total_qty != null ? String(offer.total_qty) : '', available_qty: offer ? String(offer.available_qty) : '',
    price: offer?.price_per_gpu_hour != null ? String(Number(offer.price_per_gpu_hour)) : '', notes: offer?.notes ?? '',
    min_price: offer?.min_price_per_gpu_hour != null ? String(Number(offer.min_price_per_gpu_hour)) : '',
    max_price: offer?.max_price_per_gpu_hour != null ? String(Number(offer.max_price_per_gpu_hour)) : '',
    datacenter_id: offer?.datacenter_id ?? '', address: offer?.address ?? '',
  });
  const dcs = useQuery({ queryKey: ['datacenters', 'lite'], queryFn: () => api.get<Array<{ id: string; name: string; code: string }>>('/v1/inventory/datacenters?limit=200'), enabled: hasPermission('inventory.read') });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const save = useMutation({
    mutationFn: () => {
      const body = {
        gpu_model: f.gpu_model.trim(), cooling: f.cooling || null, quantity_unit: f.quantity_unit, site: f.site.trim(), supplier: f.supplier.trim() || null,
        available_from: f.month ? `${f.month}-01` : null, total_qty: f.total_qty === '' ? null : Number(f.total_qty),
        available_qty: Number(f.available_qty), price_per_gpu_hour: f.price === '' ? null : f.price, notes: f.notes.trim() || null,
        min_price_per_gpu_hour: f.min_price === '' ? null : f.min_price, max_price_per_gpu_hour: f.max_price === '' ? null : f.max_price,
        datacenter_id: f.datacenter_id || null, address: f.address.trim() || null,
      };
      // A line a deployment manages: only the price range, data center and address are edited here.
      const managed = offer?.deployment_id ? {
        price_per_gpu_hour: body.price_per_gpu_hour, min_price_per_gpu_hour: body.min_price_per_gpu_hour, max_price_per_gpu_hour: body.max_price_per_gpu_hour,
        datacenter_id: body.datacenter_id, address: body.address } : body;
      return offer ? api.patch<Offer>(`/v1/capacity/availability/${offer.id}`, managed) : api.post<Offer>('/v1/capacity/availability', body);
    },
    onSuccess: () => { toast.success('Availability saved'); onSaved(); },
    onError: (e) => toast.error(errMessage(e, 'Could not save')),
  });
  return (
    <Modal open onClose={onClose} title={offer ? 'Edit availability' : 'Add availability'}>
      <form className="flex flex-col gap-4" onSubmit={(e: FormEvent) => { e.preventDefault(); save.mutate(); }}>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div><label className="label" htmlFor="av_model">GPU model</label>
            <input id="av_model" className="input" list="av-models" required value={f.gpu_model} onChange={set('gpu_model')} />
            <datalist id="av-models">{GPU_MODELS.map((m) => <option key={m} value={m} />)}</datalist></div>
          <div><label className="label" htmlFor="av_cool">Cooling</label>
            <select id="av_cool" className="input" value={f.cooling} onChange={set('cooling')}>
              <option value="">—</option><option value="AIR">Air</option><option value="LIQUID">Liquid</option></select></div>
          <div><label className="label" htmlFor="av_unit">Counted in</label>
            <select id="av_unit" className="input" value={f.quantity_unit} onChange={set('quantity_unit')}>
              <option value="GPUS">GPUs</option><option value="RACKS">Racks</option></select></div>
          <div><label className="label" htmlFor="av_site">Site</label>
            <input id="av_site" className="input" required value={f.site} onChange={set('site')} placeholder="Brazil, Chicago US…" /></div>
          <div><label className="label" htmlFor="av_supplier">Supplier</label>
            <input id="av_supplier" className="input" list="av-suppliers" value={f.supplier} onChange={set('supplier')} placeholder="Oracle, Kona…" />
            <datalist id="av-suppliers">{(suppliers.data ?? []).map((s) => <option key={s.id} value={s.name} />)}</datalist>
            <span className="text-xs text-grape-soft">Internal: not in the text sent to customers</span></div>
          <div><label className="label" htmlFor="av_month">Available from (month)</label>
            <input id="av_month" className="input" type="month" value={f.month} onChange={set('month')} />
            <span className="text-xs text-grape-soft">Blank = immediate</span></div>
          <div><label className="label" htmlFor="av_price">Price override per GPU-hour (US$)</label>
            <input id="av_price" className="input" type="number" min={0} step="0.0001" value={f.price} onChange={set('price')} />
            <span className="text-xs text-grape-soft">Blank: the rate card price applies</span></div>
          <div><label className="label" htmlFor="av_min">Minimum price per GPU-hour (US$)</label>
            <input id="av_min" className="input" type="number" min={0} step="0.0001" value={f.min_price} onChange={set('min_price')} />
            <span className="text-xs text-grape-soft">A deal below it needs an administrator</span></div>
          <div><label className="label" htmlFor="av_max">Maximum price per GPU-hour (US$)</label>
            <input id="av_max" className="input" type="number" min={0} step="0.0001" value={f.max_price} onChange={set('max_price')} />
            <span className="text-xs text-grape-soft">Proposed as the price of a new deal</span></div>
          {(dcs.data ?? []).length > 0 && (
            <div><label className="label" htmlFor="av_dc">Data center (Inventory)</label>
              <select id="av_dc" className="input" value={f.datacenter_id} onChange={set('datacenter_id')}>
                <option value="">—</option>{(dcs.data ?? []).map((d) => <option key={d.id} value={d.id}>{d.name}</option>)}</select></div>
          )}
          <div className="sm:col-span-3"><label className="label" htmlFor="av_addr">Address</label>
            <input id="av_addr" className="input" value={f.address} onChange={set('address')} placeholder={f.datacenter_id ? 'Blank: the data center address is used' : 'Street, number, city, state, postal code, country'} /></div>
          <div><label className="label" htmlFor="av_total">Total</label>
            <input id="av_total" className="input" type="number" min={0} step={f.quantity_unit === 'GPUS' ? 8 : 1} value={f.total_qty} onChange={set('total_qty')} /></div>
          <div><label className="label" htmlFor="av_avail">Available at the moment</label>
            <input id="av_avail" className="input" type="number" min={0} step={f.quantity_unit === 'GPUS' ? 8 : 1} required value={f.available_qty} onChange={set('available_qty')} /></div>
        </div>
        <div><label className="label" htmlFor="av_notes">Notes</label><textarea id="av_notes" className="input" rows={2} value={f.notes} onChange={set('notes')} /></div>
        <div className="flex justify-end gap-3">
          <button type="button" className="btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn-primary" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save'}</button>
        </div>
      </form>
    </Modal>
  );
}
