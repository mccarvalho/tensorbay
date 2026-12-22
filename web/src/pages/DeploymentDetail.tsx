// One deployment: checklist by workstream, who does what, costs (restricted), purchase orders and updates.
import { useState, type FormEvent } from 'react';
import { Link, useParams } from 'react-router-dom';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { hasPermission } from '../permissions';
import { useToast, errMessage } from '../components/toast';
import { Badge, EmptyState, ErrorState, Modal, Spinner } from '../components/ui';
import DateInput from '../components/DateInput';
import { fmtDate, fmtDateTime } from '../dates';
import {
  COST_CATEGORIES, HEALTH_LABEL, HEALTH_TONE, MILESTONE_STATUS, PARTY_ROLES, PHASE_LABEL, STATUS_TONE,
  label, money, qtyText, type Cost, type DeploymentDetail as Detail, type Milestone, type Party,
} from '../deployments';

type Tab = 'checklist' | 'parties' | 'costs' | 'orders' | 'inventory' | 'updates';

export default function DeploymentDetail() {
  const { id = '' } = useParams();
  const qc = useQueryClient();
  const toast = useToast();
  const canWrite = hasPermission('deployment.write');
  const [tab, setTab] = useState<Tab>('checklist');
  const [folders, setFolders] = useState<Array<{ name: string; url: string }> | null>(null);
  const q = useQuery({ queryKey: ['deployment', id], queryFn: () => api.get<Detail>(`/v1/deployments/${id}`) });
  // Every change returns the whole deployment: put it in the cache.
  const apply = (d: Detail) => { qc.setQueryData(['deployment', id], d); qc.invalidateQueries({ queryKey: ['deployments'] }); qc.invalidateQueries({ queryKey: ['capacity', 'availability'] }); };
  const fail = (m: string) => (e: unknown) => toast.error(errMessage(e, m));
  const patch = useMutation({
    mutationFn: (body: Record<string, unknown>) => api.patch<Detail>(`/v1/deployments/${id}`, body),
    onSuccess: apply, onError: fail('Could not save'),
  });
  const drive = useMutation({
    mutationFn: () => api.post<{ folders: Array<{ name: string; url: string }> }>(`/v1/deployments/${id}/drive-folder`, {}),
    onSuccess: (r) => setFolders(r.folders), onError: fail('Could not open the Drive folders'),
  });

  if (q.isLoading) return <Spinner label="Loading deployment…" />;
  if (q.isError || !q.data) return <ErrorState error={q.error} />;
  const d = q.data;
  const cancelled = d.phase === 'CANCELLED';
  const tabs: Array<[Tab, string]> = [['checklist', 'Checklist'], ['parties', `Parties (${d.parties.length})`],
    ...(d.costs ? [['costs', 'Costs'] as [Tab, string]] : []), ['orders', `Purchase orders (${d.orders.length})`],
    ...(d.type === 'OWN_HARDWARE' ? [['inventory', 'Inventory'] as [Tab, string]] : []), ['updates', `Updates (${d.updates.length})`]];

  return (
    <div className="flex flex-col gap-6">
      <Link to="/deployments" className="text-sm text-grape-soft hover:text-white">← Deployments</Link>
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="flex flex-col gap-2">
          <span className="eyebrow">{d.code} · {d.type === 'CLOUD_PROVIDER' ? 'CLOUD PROVIDER' : 'OWN HARDWARE'}</span>
          <h1 className="text-2xl md:text-3xl" data-testid="dep-title">{d.name}</h1>
          <div className="flex flex-wrap items-center gap-2 text-sm text-grape-soft">
            <Badge tone={HEALTH_TONE[d.health] ?? 'neutral'}>{HEALTH_LABEL[d.health] ?? d.health}</Badge>
            <span>{PHASE_LABEL[d.phase] ?? d.phase}</span><span>·</span>
            <span className="text-white">{d.gpu_model}{d.cooling ? ` · ${d.cooling === 'AIR' ? 'Air' : 'Liquid'}` : ''}</span><span>·</span>
            <span>{qtyText(d)}</span><span>·</span><span>{d.site_label}</span>
            {d.owner && <><span>·</span><span>Owner: <span className="text-white">{d.owner}</span></span></>}
          </div>
        </div>
        <div className="flex items-center gap-2">
        {canWrite && <button type="button" className="btn-ghost text-sm" data-testid="drive-folders" disabled={drive.isPending} onClick={() => drive.mutate()}>{drive.isPending ? 'Opening…' : 'Drive folders'}</button>}
        {canWrite && (
          <button type="button" className={`btn-ghost text-sm ${cancelled ? '' : 'text-flamingo'}`}
            onClick={() => { if (cancelled || confirm('Cancel this deployment? It leaves the availability list.')) patch.mutate({ cancelled: !cancelled }); }}>
            {cancelled ? 'Reopen' : 'Cancel deployment'}
          </button>
        )}
        </div>
      </div>
      <Modal open={!!folders} onClose={() => setFolders(null)} title="Drive folders">
        <div className="flex flex-col gap-2" data-testid="drive-links">
          <p className="text-sm text-grape-soft">Supply Chain / {d.code}. Put each contract, invoice, policy and checklist in the folder of the party it belongs to.</p>
          {folders?.map((f) => <a key={f.url} href={f.url} target="_blank" rel="noreferrer" className="text-cyan hover:underline">{f.name}</a>)}
        </div>
      </Modal>

      <div className="grid grid-cols-1 gap-4 lg:grid-cols-4" data-testid="dep-summary">
        <div className="card flex flex-col gap-1 p-4">
          <span className="label">Progress</span>
          <span className="text-2xl font-bold text-white">{d.progress_pct}%</span>
          <div className="h-1.5 rounded-full bg-white/10"><div className="h-1.5 rounded-full bg-cyan" style={{ width: `${d.progress_pct}%` }} /></div>
          <span className="text-xs text-grape-soft">{d.next_milestone ? `Next: ${d.next_milestone}${d.next_milestone_date ? ` · ${fmtDate(d.next_milestone_date)}` : ''}` : 'Nothing open'}</span>
        </div>
        <div className="card flex flex-col gap-2 p-4">
          <span className="label">Ready for service</span>
          <span className="text-lg font-semibold text-white">{d.rfs_forecast ? fmtDate(d.rfs_forecast) : 'No date yet'}</span>
          <label className="text-xs text-grape-soft" htmlFor="dep_release">Offer to sales from</label>
          {canWrite ? <DateInput id="dep_release" className="input py-1 text-sm" value={d.commercial_release_date}
            onChange={(e) => patch.mutate({ commercial_release_date: e.target.value || null })} />
            : <span className="text-white">{fmtDate(d.commercial_release_date) || '—'}</span>}
          <span className="text-xs text-grape-soft">{d.managed_availability ? 'In the availability list' : 'Not in the availability list'}</span>
        </div>
        <div className="card flex flex-col gap-1 p-4" data-testid="dep-window">
          <span className="label">Delivery period (purchase contract)</span>
          {d.window ? (
            <>
              <span className="text-lg font-semibold text-white">{fmtDate(d.window.earliest)} to {fmtDate(d.window.latest)}</span>
              <span className="text-xs text-grape-soft">6 to 13 months from {fmtDate(d.window.clock_start)}, the last of order confirmation, installment 1 and homologation.</span>
            </>
          ) : <span className="text-sm text-grape-soft">Starts when the order is confirmed, installment 1 is paid and the homologation is concluded.</span>}
        </div>
        <PowerCard d={d} canWrite={canWrite} onSave={(body) => patch.mutate(body)} />
      </div>

      <div className="flex flex-wrap gap-1 border-b border-white/10" role="tablist">
        {tabs.map(([k, v]) => (
          <button key={k} type="button" role="tab" aria-selected={tab === k} data-testid={`tab-${k}`} onClick={() => setTab(k)}
            className={`px-4 py-2 text-sm ${tab === k ? 'border-b-2 border-cyan text-white' : 'text-grape-soft hover:text-white'}`}>{v}</button>
        ))}
      </div>

      {tab === 'checklist' && <Checklist d={d} canWrite={canWrite} onChange={apply} />}
      {tab === 'parties' && <Parties d={d} canWrite={canWrite} onChange={apply} />}
      {tab === 'costs' && d.costs && <Costs d={d} canWrite={canWrite} onChange={apply} />}
      {tab === 'orders' && <Orders d={d} />}
      {tab === 'inventory' && <InventoryHandover d={d} canWrite={canWrite} />}
      {tab === 'updates' && <Updates d={d} canWrite={canWrite} onChange={apply} />}
    </div>
  );
}

function PowerCard({ d, canWrite, onSave }: { d: Detail; canWrite: boolean; onSave: (b: Record<string, unknown>) => void }) {
  const field = (k: 'power_required_kw' | 'power_contracted_kw' | 'power_energized_kw', title: string, editable: boolean) => (
    <div className="flex items-center justify-between gap-2 text-sm">
      <span className="text-grape-soft">{title}</span>
      {editable && canWrite ? (
        <input type="number" min={0} step="0.1" aria-label={title} className="input w-28 py-0.5 text-right text-sm" defaultValue={d[k] ?? ''}
          onBlur={(e) => { const v = e.target.value; if (v !== String(d[k] ?? '')) onSave({ [k]: v === '' ? null : v }); }} />
      ) : <span className="text-white">{d[k] != null ? `${Number(d[k]).toLocaleString('en-US')} kW` : '—'}</span>}
    </div>
  );
  return (
    <div className="card flex flex-col gap-1 p-4" data-testid="dep-power">
      <span className="label">Power (IT load)</span>
      {field('power_required_kw', 'Needed (estimate)', true)}
      {field('power_contracted_kw', 'Contracted (data center)', true)}
      {field('power_energized_kw', 'Energized', true)}
    </div>
  );
}

// --------------------------------------------------------------------------- //
// Checklist
// --------------------------------------------------------------------------- //
function Checklist({ d, canWrite, onChange }: { d: Detail; canWrite: boolean; onChange: (d: Detail) => void }) {
  const toast = useToast();
  const [adding, setAdding] = useState<string | null>(null);
  const [name, setName] = useState('');
  const upd = useMutation({
    mutationFn: ({ mid, body }: { mid: string; body: Record<string, unknown> }) => api.patch<Detail>(`/v1/deployments/${d.id}/milestones/${mid}`, body),
    onSuccess: onChange, onError: (e) => toast.error(errMessage(e, 'Could not save')),
  });
  const add = useMutation({
    mutationFn: (ws: string) => api.post<Detail>(`/v1/deployments/${d.id}/milestones`, { workstream: ws, name: name.trim() }),
    onSuccess: (x) => { onChange(x); setAdding(null); setName(''); }, onError: (e) => toast.error(errMessage(e, 'Could not add')),
  });
  const del = useMutation({
    mutationFn: (mid: string) => api.del<Detail>(`/v1/deployments/${d.id}/milestones/${mid}`),
    onSuccess: onChange, onError: (e) => toast.error(errMessage(e, 'Could not remove')),
  });
  const save = (m: Milestone, body: Record<string, unknown>) => upd.mutate({ mid: m.id, body });
  return (
    <div className="flex flex-col gap-6" data-testid="checklist">
      {d.workstreams.map(([key, title]) => {
        const items = d.milestones.filter((m) => m.workstream === key);
        if (!items.length && !canWrite) return null;
        const done = items.filter((m) => m.status === 'DONE').length;
        return (
          <section key={key} className="flex flex-col gap-2" data-testid={`ws-${key}`}>
            <div className="flex items-center justify-between">
              <span className="eyebrow">{title.toUpperCase()}</span>
              <span className="text-xs text-grape-soft">{done} of {items.length} done</span>
            </div>
            <div className="table-wrap overflow-x-auto">
              <table className="w-full text-sm">
                <thead><tr className="text-left text-xs text-grape-soft">
                  <th className="py-1 pr-3 font-normal">Step</th><th className="py-1 pr-3 font-normal">Owner</th><th className="py-1 pr-3 font-normal">Status</th>
                  <th className="py-1 pr-3 font-normal">Planned</th><th className="py-1 pr-3 font-normal">Forecast</th><th className="py-1 pr-3 font-normal">Done on</th><th /></tr></thead>
                <tbody>
                  {items.map((m) => (
                    <tr key={m.id} className="border-t border-white/5 align-top" data-testid={`ms-${m.code}`}>
                      <td className="min-w-[260px] py-2 pr-3">
                        <span className="font-medium text-white">{m.name}</span>{m.is_gate && <span className="ml-2 rounded-full border border-cyan/40 px-1.5 text-[10px] text-cyan" title="Starts a contract deadline or closes a phase">key step</span>}
                        {m.clause && <span className="block text-xs text-cyan/80">{m.clause}</span>}
                        {m.note && <span className="block text-xs text-grape-soft">{m.note}</span>}
                        {m.status === 'BLOCKED' && <span className="block text-xs text-flamingo">Blocked: {m.blocked_reason || 'no reason given'}</span>}
                      </td>
                      <td className="py-2 pr-3">{canWrite
                        ? <input className="input w-44 py-1 text-sm" aria-label={`Owner of ${m.name}`} defaultValue={m.owner ?? ''} onBlur={(e) => { if (e.target.value !== (m.owner ?? '')) save(m, { owner: e.target.value || null }); }} />
                        : (m.owner ?? '—')}</td>
                      <td className="py-2 pr-3">{canWrite ? (
                        <select className="input w-36 min-w-[9rem] py-1 text-sm" aria-label={`Status of ${m.name}`} value={m.status}
                          onChange={(e) => {
                            const status = e.target.value;
                            if (status === 'BLOCKED') { const why = prompt('What is blocking this step?') ?? ''; save(m, { status, blocked_reason: why || null }); } else save(m, { status });
                          }}>
                          {MILESTONE_STATUS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
                      ) : <Badge tone={STATUS_TONE[m.status] ?? 'neutral'}>{label(MILESTONE_STATUS, m.status)}</Badge>}</td>
                      {(['planned_date', 'forecast_date', 'actual_date'] as const).map((k) => (
                        <td key={k} className="py-2 pr-3">{canWrite
                          ? <DateInput className="input w-40 min-w-[10rem] py-1 text-sm" aria-label={`${k.replace('_date', '')} date of ${m.name}`} value={m[k]} onChange={(e) => { if ((e.target.value || null) !== m[k]) save(m, { [k]: e.target.value || null }); }} />
                          : (fmtDate(m[k]) || '—')}</td>
                      ))}
                      <td className="py-2 text-right">{canWrite && m.code !== 'RFS' && (
                        <button type="button" className="btn-ghost px-2 py-0.5 text-xs text-flamingo" onClick={() => { if (confirm(`Remove "${m.name}"?`)) del.mutate(m.id); }}>Remove</button>)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {canWrite && (adding === key ? (
              <form className="flex gap-2" onSubmit={(e: FormEvent) => { e.preventDefault(); if (name.trim()) add.mutate(key); }}>
                <input className="input flex-1" autoFocus aria-label="New step" placeholder="New step" value={name} onChange={(e) => setName(e.target.value)} />
                <button type="submit" className="btn-primary px-3 py-1 text-sm">Add</button>
                <button type="button" className="btn-ghost px-3 py-1 text-sm" onClick={() => { setAdding(null); setName(''); }}>Cancel</button>
              </form>
            ) : <button type="button" className="btn-ghost self-start px-3 py-1 text-xs" onClick={() => setAdding(key)}>+ Add step</button>)}
          </section>
        );
      })}
    </div>
  );
}

// --------------------------------------------------------------------------- //
// Parties
// --------------------------------------------------------------------------- //
function Parties({ d, canWrite, onChange }: { d: Detail; canWrite: boolean; onChange: (d: Detail) => void }) {
  const toast = useToast();
  const [edit, setEdit] = useState<Party | 'new' | null>(null);
  const del = useMutation({
    mutationFn: (pid: string) => api.del<Detail>(`/v1/deployments/${d.id}/parties/${pid}`),
    onSuccess: onChange, onError: (e) => toast.error(errMessage(e, 'Could not remove')),
  });
  return (
    <div className="flex flex-col gap-3" data-testid="parties">
      {canWrite && <button type="button" className="btn-primary self-end px-3 py-1.5 text-sm" onClick={() => setEdit('new')}>+ Add party</button>}
      {d.parties.length === 0 ? <EmptyState title="No parties yet" hint="Who supplies, assembles, installs and hosts this deployment." /> : (
        <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
          {d.parties.map((p) => (
            <div key={p.id} className="card flex flex-col gap-1 p-4">
              <div className="flex items-center justify-between"><span className="font-semibold text-white">{p.name}</span><Badge tone="grape">{label(PARTY_ROLES, p.role)}</Badge></div>
              {p.legal_entity && <span className="text-xs text-grape-soft">Our entity: <span className="text-white">{p.legal_entity}</span></span>}
              {p.contract_ref && <span className="text-xs text-grape-soft">Contract: <span className="text-white">{p.contract_ref}</span></span>}
              {p.scope && <span className="text-sm text-grape-soft">{p.scope}</span>}
              {p.contact && <span className="text-xs text-grape-soft">{p.contact}</span>}
              {canWrite && <div className="mt-1 flex gap-2">
                <button type="button" className="btn-ghost px-2 py-0.5 text-xs" onClick={() => setEdit(p)}>Edit</button>
                <button type="button" className="btn-ghost px-2 py-0.5 text-xs text-flamingo" onClick={() => { if (confirm(`Remove ${p.name}?`)) del.mutate(p.id); }}>Remove</button></div>}
            </div>
          ))}
        </div>
      )}
      {edit && <PartyModal d={d} party={edit === 'new' ? null : edit} onClose={() => setEdit(null)} onSaved={(x) => { onChange(x); setEdit(null); }} />}
    </div>
  );
}

function PartyModal({ d, party, onClose, onSaved }: { d: Detail; party: Party | null; onClose: () => void; onSaved: (d: Detail) => void }) {
  const toast = useToast();
  const suppliers = useQuery({ queryKey: ['suppliers', 'lite'], queryFn: () => api.get<Array<{ id: string; name: string }>>('/v1/suppliers?limit=200'), enabled: hasPermission('supplier.read') });
  const [f, setF] = useState({ name: party?.name ?? '', role: party?.role ?? 'OTHER', legal_entity: party?.legal_entity ?? '', contract_ref: party?.contract_ref ?? '', scope: party?.scope ?? '', contact: party?.contact ?? '' });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const save = useMutation({
    mutationFn: () => {
      const sup = (suppliers.data ?? []).find((s) => s.name.toLowerCase() === f.name.trim().toLowerCase());
      const body = { name: f.name.trim(), role: f.role, supplier_id: sup?.id ?? party?.supplier_id ?? null, legal_entity: f.legal_entity.trim() || null,
        contract_ref: f.contract_ref.trim() || null, scope: f.scope.trim() || null, contact: f.contact.trim() || null };
      return party ? api.patch<Detail>(`/v1/deployments/${d.id}/parties/${party.id}`, body) : api.post<Detail>(`/v1/deployments/${d.id}/parties`, body);
    },
    onSuccess: onSaved, onError: (e) => toast.error(errMessage(e, 'Could not save')),
  });
  return (
    <Modal open onClose={onClose} title={party ? `Edit ${party.name}` : 'Add party'}>
      <form className="flex flex-col gap-3" onSubmit={(e: FormEvent) => { e.preventDefault(); save.mutate(); }}>
        <div><label className="label" htmlFor="pt_name">Name</label>
          <input id="pt_name" className="input" list="pt-suppliers" required value={f.name} onChange={set('name')} />
          <datalist id="pt-suppliers">{(suppliers.data ?? []).map((s) => <option key={s.id} value={s.name} />)}</datalist></div>
        <div><label className="label" htmlFor="pt_role">Role</label>
          <select id="pt_role" className="input" value={f.role} onChange={set('role')}>{PARTY_ROLES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
        <div><label className="label" htmlFor="pt_entity">Our legal entity on the contract</label><input id="pt_entity" className="input" value={f.legal_entity} onChange={set('legal_entity')} /></div>
        <div><label className="label" htmlFor="pt_ref">Contract reference</label><input id="pt_ref" className="input" value={f.contract_ref} onChange={set('contract_ref')} /></div>
        <div><label className="label" htmlFor="pt_scope">Scope</label><textarea id="pt_scope" className="input" rows={2} value={f.scope} onChange={set('scope')} /></div>
        <div><label className="label" htmlFor="pt_contact">Contact</label><input id="pt_contact" className="input" value={f.contact} onChange={set('contact')} /></div>
        <div className="flex justify-end gap-3"><button type="button" className="btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn-primary" disabled={save.isPending}>Save</button></div>
      </form>
    </Modal>
  );
}

// --------------------------------------------------------------------------- //
// Costs (only for Supply Chain, Finance and admins: the API does not send them to anyone else)
// --------------------------------------------------------------------------- //
function Costs({ d, canWrite, onChange }: { d: Detail; canWrite: boolean; onChange: (d: Detail) => void }) {
  const toast = useToast();
  const [edit, setEdit] = useState<Cost | 'new' | null>(null);
  const del = useMutation({
    mutationFn: (cid: string) => api.del<Detail>(`/v1/deployments/${d.id}/costs/${cid}`),
    onSuccess: onChange, onError: (e) => toast.error(errMessage(e, 'Could not remove')),
  });
  const costs = d.costs ?? [];
  return (
    <div className="flex flex-col gap-4" data-testid="costs">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-6">
          {(d.cost_totals ?? []).filter((t) => Number(t.planned) || Number(t.paid)).map((t) => (
            <div key={t.currency} className="flex flex-col"><span className="label">Total {t.currency}</span>
              <span className="text-lg font-semibold text-white">{money(t.planned, t.currency)}</span>
              <span className="text-xs text-grape-soft">Paid {money(t.paid, t.currency)}</span></div>
          ))}
        </div>
        {canWrite && <button type="button" className="btn-primary px-3 py-1.5 text-sm" onClick={() => setEdit('new')}>+ Add cost</button>}
      </div>
      <div className="table-wrap overflow-x-auto">
        <table className="w-full text-sm">
          <thead><tr className="text-left text-xs text-grape-soft"><th className="py-1 pr-3 font-normal">Cost</th><th className="py-1 pr-3 font-normal">Supplier</th>
            <th className="py-1 pr-3 text-right font-normal">Planned</th><th className="py-1 pr-3 text-right font-normal">Paid</th><th className="py-1 pr-3 font-normal">Due</th>
            <th className="py-1 pr-3 font-normal">Status</th><th /></tr></thead>
          <tbody>
            {costs.map((c) => (
              <tr key={c.id} className="border-t border-white/5 align-top" data-testid={`cost-${c.category}`}>
                <td className="py-2 pr-3"><span className="font-medium text-white">{c.description}</span><span className="block text-xs text-grape-soft">{label(COST_CATEGORIES, c.category)}{c.invoice_ref ? ` · ${c.invoice_ref}` : ''}</span>
                  {c.fx_note && <span className="block text-xs text-grape-soft">{c.fx_note}</span>}</td>
                <td className="py-2 pr-3">{c.supplier_name ?? '—'}</td>
                <td className="py-2 pr-3 text-right">{money(c.amount_planned, c.currency)}</td>
                <td className="py-2 pr-3 text-right">{money(c.amount_paid, c.currency)}</td>
                <td className="py-2 pr-3">{fmtDate(c.due_date) || '—'}</td>
                <td className="py-2 pr-3"><Badge tone={c.status === 'PAID' ? 'success' : c.status === 'INVOICED' ? 'warning' : 'neutral'}>{c.status.toLowerCase()}</Badge></td>
                <td className="py-2 text-right">{canWrite && <span className="flex justify-end gap-1">
                  <button type="button" className="btn-ghost px-2 py-0.5 text-xs" onClick={() => setEdit(c)}>Edit</button>
                  <button type="button" className="btn-ghost px-2 py-0.5 text-xs text-flamingo" onClick={() => { if (confirm(`Remove "${c.description}"?`)) del.mutate(c.id); }}>Remove</button></span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {edit && <CostModal d={d} cost={edit === 'new' ? null : edit} onClose={() => setEdit(null)} onSaved={(x) => { onChange(x); setEdit(null); }} />}
    </div>
  );
}

function CostModal({ d, cost, onClose, onSaved }: { d: Detail; cost: Cost | null; onClose: () => void; onSaved: (d: Detail) => void }) {
  const toast = useToast();
  const [f, setF] = useState({
    category: cost?.category ?? 'OTHER', description: cost?.description ?? '', supplier_name: cost?.supplier_name ?? '', currency: cost?.currency ?? 'USD',
    amount_planned: cost?.amount_planned ?? '', amount_paid: cost?.amount_paid ?? '', due_date: cost?.due_date ?? '', paid_date: cost?.paid_date ?? '',
    status: cost?.status ?? 'PLANNED', invoice_ref: cost?.invoice_ref ?? '', fx_note: cost?.fx_note ?? '',
  });
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  // The contract is in USD and paid in BRL at the PTAX: the rate gives the reais paid and is kept in the note.
  const [ptax, setPtax] = useState('');
  const usd = Number(f.amount_paid || f.amount_planned || 0);
  const brl = Number(ptax) > 0 && usd > 0 ? usd * Number(ptax) : 0;
  function setRate(v: string) {
    setPtax(v);
    const r = Number(v), u = Number(f.amount_paid || f.amount_planned || 0);
    if (r > 0 && u > 0) setF({ ...f, fx_note: `R$ ${(u * r).toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })} at PTAX ${v}` });
  }
  const save = useMutation({
    mutationFn: () => {
      const body = { category: f.category, description: f.description.trim(), supplier_name: f.supplier_name.trim() || null, currency: f.currency,
        amount_planned: f.amount_planned === '' ? null : f.amount_planned, amount_paid: f.amount_paid === '' ? null : f.amount_paid,
        due_date: f.due_date || null, paid_date: f.paid_date || null, status: f.status, invoice_ref: f.invoice_ref.trim() || null, fx_note: f.fx_note.trim() || null };
      return cost ? api.patch<Detail>(`/v1/deployments/${d.id}/costs/${cost.id}`, body) : api.post<Detail>(`/v1/deployments/${d.id}/costs`, body);
    },
    onSuccess: onSaved, onError: (e) => toast.error(errMessage(e, 'Could not save')),
  });
  return (
    <Modal open onClose={onClose} size="wide" title={cost ? 'Edit cost' : 'Add cost'}>
      <form className="flex flex-col gap-4" onSubmit={(e: FormEvent) => { e.preventDefault(); save.mutate(); }}>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div className="sm:col-span-2"><label className="label" htmlFor="c_desc">Description</label><input id="c_desc" className="input" required value={f.description} onChange={set('description')} /></div>
          <div><label className="label" htmlFor="c_cat">Category</label><select id="c_cat" className="input" value={f.category} onChange={set('category')}>{COST_CATEGORIES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
          <div><label className="label" htmlFor="c_sup">Supplier</label><input id="c_sup" className="input" value={f.supplier_name} onChange={set('supplier_name')} /></div>
          <div><label className="label" htmlFor="c_cur">Currency</label><select id="c_cur" className="input" value={f.currency} onChange={set('currency')}><option>USD</option><option>BRL</option><option>EUR</option></select></div>
          <div><label className="label" htmlFor="c_st">Status</label><select id="c_st" className="input" value={f.status} onChange={set('status')}><option value="PLANNED">Planned</option><option value="INVOICED">Invoiced</option><option value="PAID">Paid</option></select></div>
          <div><label className="label" htmlFor="c_plan">Planned amount</label><input id="c_plan" className="input" type="number" min={0} step="0.01" value={f.amount_planned} onChange={set('amount_planned')} /></div>
          <div><label className="label" htmlFor="c_paid">Paid amount</label><input id="c_paid" className="input" type="number" min={0} step="0.01" value={f.amount_paid} onChange={set('amount_paid')} /></div>
          <div><label className="label" htmlFor="c_inv">Invoice</label><input id="c_inv" className="input" value={f.invoice_ref} onChange={set('invoice_ref')} /></div>
          <div><label className="label" htmlFor="c_due">Due date</label><DateInput id="c_due" className="input" value={f.due_date} onChange={set('due_date')} /></div>
          <div><label className="label" htmlFor="c_pdate">Paid on</label><DateInput id="c_pdate" className="input" value={f.paid_date} onChange={set('paid_date')} /></div>
          <div><label className="label" htmlFor="c_fx">Exchange rate note</label><input id="c_fx" className="input" value={f.fx_note} onChange={set('fx_note')} placeholder="PTAX sell rate used" /></div>
          {f.currency === 'USD' && (
            <div><label className="label" htmlFor="c_ptax">PTAX (R$ per US$)</label>
              <input id="c_ptax" className="input" type="number" min={0} step="0.0001" value={ptax} onChange={(e) => setRate(e.target.value)} />
              {brl > 0 && <span className="text-xs text-grape-soft">= R$ {brl.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}</span>}
            </div>
          )}
        </div>
        <div className="flex justify-end gap-3"><button type="button" className="btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn-primary" disabled={save.isPending}>Save</button></div>
      </form>
    </Modal>
  );
}

// --------------------------------------------------------------------------- //
// Purchase orders and updates
// --------------------------------------------------------------------------- //
function Orders({ d }: { d: Detail }) {
  return (
    <div className="flex flex-col gap-3" data-testid="orders">
      {d.orders.length === 0 ? (
        <EmptyState title="No purchase order linked" hint="Open Procurement, create the purchase order with its delivery lot and link it to this deployment." />
      ) : d.orders.map((o) => (
        <div key={o.id} className="card flex flex-wrap items-center justify-between gap-3 p-4">
          <div><span className="font-semibold text-white">{o.reference}</span>
            <span className="block text-xs text-grape-soft">{o.servers} servers · {o.gpus_total.toLocaleString('en-US')} GPUs · {o.status.toLowerCase().replace('_', ' ')}</span></div>
          <div className="text-right text-sm"><span className="block text-grape-soft">Next delivery {o.next_delivery ? fmtDate(o.next_delivery) : 'not scheduled'}</span>
            {o.total_value != null && <span className="text-white">{money(o.total_value, o.currency ?? 'USD')}</span>}</div>
        </div>
      ))}
      <Link to="/procurement" className="btn-ghost self-start px-3 py-1.5 text-sm">Open Procurement</Link>
    </div>
  );
}

function Updates({ d, canWrite, onChange }: { d: Detail; canWrite: boolean; onChange: (d: Detail) => void }) {
  const toast = useToast();
  const [text, setText] = useState('');
  const post = useMutation({
    mutationFn: () => api.post<Detail>(`/v1/deployments/${d.id}/updates`, { body: text.trim() }),
    onSuccess: (x) => { onChange(x); setText(''); }, onError: (e) => toast.error(errMessage(e, 'Could not post')),
  });
  return (
    <div className="flex flex-col gap-4" data-testid="updates">
      {canWrite && (
        <form className="flex flex-col gap-2" onSubmit={(e: FormEvent) => { e.preventDefault(); if (text.trim()) post.mutate(); }}>
          <textarea className="input" rows={3} aria-label="New update" placeholder="What happened? Decisions, calls, documents received…" value={text} onChange={(e) => setText(e.target.value)} />
          <button type="submit" className="btn-primary self-end px-3 py-1.5 text-sm" disabled={post.isPending || !text.trim()}>Post update</button>
        </form>
      )}
      {d.updates.length === 0 ? <EmptyState title="No updates yet" hint="Notes from the team appear here, newest first." /> : d.updates.map((u) => (
        <div key={u.id} className="card p-4"><div className="flex justify-between text-xs text-grape-soft"><span>{u.author ?? '—'}</span><span>{fmtDateTime(u.created_at)}</span></div>
          <p className="mt-1 whitespace-pre-wrap text-sm text-white">{u.body}</p></div>
      ))}
    </div>
  );
}


function InventoryHandover({ d, canWrite }: { d: Detail; canWrite: boolean }) {
  const toast = useToast();
  const qc = useQueryClient();
  const [text, setText] = useState('');
  const [partial, setPartial] = useState(false);
  const done = useQuery({
    queryKey: ['deployment-cluster', d.code],
    queryFn: () => api.get<Array<{ id: string; code: string }>>('/v1/inventory/clusters?limit=500'),
    select: (rows) => rows.some((c) => c.code === `CL-${d.code}`),
    retry: false,
  });
  const mut = useMutation({
    mutationFn: () => api.post<{ servers: number; gpus: number; cluster: string }>(`/v1/deployments/${d.id}/handover`, { csv: text, partial }),
    onSuccess: (r) => {
      toast.success(`${r.servers} servers and ${r.gpus} GPUs are now in Inventory (cluster ${r.cluster})`);
      setText('');
      qc.invalidateQueries({ queryKey: ['deployment-cluster', d.code] });
      qc.invalidateQueries({ queryKey: ['deployment', d.id] });
    },
    onError: (e) => toast.error(errMessage(e, 'Could not hand over to Inventory')),
  });
  const gpus = d.gpus_total;
  const sample = 'server_serial,gpu_serial,rack\nSRV0001,GPU0001-1,A\nSRV0001,GPU0001-2,A\n';
  const rows = text.trim() ? Math.max(text.trim().split(/\r?\n/).length - 1, 0) : 0;
  function pick(f: File | undefined) { if (f) void f.text().then(setText); }
  function download() {
    const a = document.createElement('a');
    a.href = URL.createObjectURL(new Blob([sample], { type: 'text/csv' }));
    a.download = `${d.code}-serials-template.csv`;
    a.click();
  }
  if (done.data) {
    return <div className="card p-4 text-sm" data-testid="handover-done">This deployment is in Inventory (cluster <span className="text-white">CL-{d.code}</span>). Signed deals mark its GPUs as allocated.</div>;
  }
  return (
    <div className="card flex flex-col gap-3 p-4" data-testid="handover">
      <span className="eyebrow">HAND OVER TO INVENTORY</span>
      <p className="text-sm text-grape-soft">
        When the servers are received, upload their serial numbers: one row per GPU with <code>server_serial</code>, <code>gpu_serial</code> and optionally <code>rack</code>.
        This deployment has {gpus} GPUs. Each server becomes an Inventory asset under the data center; GPUs held by signed deals start as allocated.
        Purchase costs are not copied to Inventory.
      </p>
      {canWrite ? (
        <>
          <div className="flex flex-wrap items-center gap-3">
            <input type="file" accept=".csv,text/csv" aria-label="Serial numbers file" onChange={(e) => pick(e.target.files?.[0])} />
            <button type="button" className="btn-ghost text-xs" onClick={download}>Download example</button>
          </div>
          <textarea className="input min-h-[140px] font-mono text-xs" aria-label="Serial numbers (CSV)" value={text} onChange={(e) => setText(e.target.value)}
            placeholder={sample} />
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={partial} onChange={(e) => setPartial(e.target.checked)} /> Partial handover (fewer than {gpus} GPUs)</label>
          <div className="flex items-center justify-between">
            <span className="text-xs text-grape-soft">{rows} of {gpus} GPUs in the list</span>
            <button type="button" className="btn-primary" disabled={!text.trim() || mut.isPending} data-testid="handover-submit" onClick={() => mut.mutate()}>Hand over</button>
          </div>
        </>
      ) : <span className="text-sm text-grape-soft">Only Supply Chain can hand over to Inventory.</span>}
    </div>
  );
}
