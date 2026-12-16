// Supply Chain: every GPU deployment (energy and data center, purchase, assembly, shipping, installation) in one list.
import { useMemo, useState, type FormEvent } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import { useMutation, useQuery } from '@tanstack/react-query';
import { api } from '../api';
import { hasPermission } from '../permissions';
import { GPU_MODELS } from '../constants';
import { useToast, errMessage } from '../components/toast';
import { Badge, DataTable, EmptyState, ErrorState, KpiCard, Modal, SectionHeader, Spinner, type Column } from '../components/ui';
import DateInput from '../components/DateInput';
import { fmtDate } from '../dates';
import {
  HEALTH_LABEL, HEALTH_TONE, PARTY_ROLES, PHASE_LABEL, qtyText, type DeploymentDetail, type DeploymentSummary,
} from '../deployments';

export default function Deployments() {
  const canWrite = hasPermission('deployment.write');
  const [creating, setCreating] = useState(false);
  const q = useQuery({ queryKey: ['deployments'], queryFn: () => api.get<DeploymentSummary[]>('/v1/deployments') });
  const rows = q.data ?? [];
  const kpis = useMemo(() => {
    const live = rows.filter((d) => d.phase !== 'CANCELLED' && d.phase !== 'READY');
    return {
      active: live.length,
      gpus: live.reduce((s, d) => s + d.gpus_total, 0),
      risk: live.filter((d) => d.health === 'AT_RISK' || d.health === 'DELAYED').length,
      ready: rows.filter((d) => d.phase === 'READY').length,
    };
  }, [rows]);

  const cols: Array<Column<DeploymentSummary>> = [
    { key: 'name', header: 'Deployment', render: (d) => (
      <Link to={`/deployments/${d.id}`} className="block min-w-[200px]">
        <span className="font-medium text-white">{d.name}</span>
        <span className="block text-xs text-grape-soft">{d.code} · {d.type === 'CLOUD_PROVIDER' ? 'Cloud provider' : 'Own hardware'}</span>
      </Link>
    ) },
    { key: 'gpu', header: 'GPUs', render: (d) => (
      <span><span className="text-white">{d.gpu_model}{d.cooling ? ` · ${d.cooling === 'AIR' ? 'Air' : 'Liquid'}` : ''}</span>
        <span className="block text-xs text-grape-soft">{qtyText(d)}</span></span>
    ) },
    { key: 'site', header: 'Site', render: (d) => d.site_label },
    { key: 'phase', header: 'Phase', render: (d) => PHASE_LABEL[d.phase] ?? d.phase },
    { key: 'health', header: 'Status', render: (d) => <Badge tone={HEALTH_TONE[d.health] ?? 'neutral'}>{HEALTH_LABEL[d.health] ?? d.health}</Badge> },
    { key: 'progress', header: 'Progress', render: (d) => (
      <div className="w-32">
        <div className="h-1.5 rounded-full bg-white/10"><div className="h-1.5 rounded-full bg-cyan" style={{ width: `${d.progress_pct}%` }} /></div>
        <span className="text-xs text-grape-soft">{d.progress_pct}%{d.open_blocked ? ` · ${d.open_blocked} blocked` : ''}</span>
      </div>
    ) },
    { key: 'next', header: 'Next step', render: (d) => d.next_milestone
      ? <span><span className="text-white">{d.next_milestone}</span>{d.next_milestone_date && <span className="block text-xs text-grape-soft">{fmtDate(d.next_milestone_date)}</span>}</span>
      : <span className="text-grape-soft">—</span> },
    { key: 'rfs', header: 'Ready for service', render: (d) => (
      <span>{d.rfs_forecast ? fmtDate(d.rfs_forecast) : <span className="text-grape-soft">no date</span>}
        {d.commercial_release_date && <span className="block text-xs text-grape-soft">Offered from {fmtDate(d.commercial_release_date)}</span>}</span>
    ) },
  ];

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <SectionHeader eyebrow="SUPPLY CHAIN · DEPLOYMENTS" title="Deployments"
          description="Every GPU purchase from the energy and data center contract to the first token. The sales team sees only the GPUs, location and month in the availability list." />
        {canWrite && <button type="button" className="btn-primary" onClick={() => setCreating(true)} data-testid="new-deployment">+ New deployment</button>}
      </div>
      <div className="grid grid-cols-2 gap-4 lg:grid-cols-4">
        <KpiCard label="In progress" value={String(kpis.active)} accent="white" />
        <KpiCard label="GPUs on the way" value={kpis.gpus.toLocaleString('en-US')} accent="cyan" />
        <KpiCard label="At risk or delayed" value={String(kpis.risk)} accent="flamingo" />
        <KpiCard label="Ready for service" value={String(kpis.ready)} accent="grape" />
      </div>
      {q.isLoading ? <Spinner label="Loading deployments…" /> : q.isError ? <ErrorState error={q.error} /> : (
        <DataTable columns={cols} rows={rows} rowKey={(d) => d.id}
          empty={<EmptyState title="No deployments yet" hint="Create one for each GPU purchase: it starts with the checklist of the contracts." />} />
      )}
      {creating && <NewDeployment onClose={() => setCreating(false)} />}
    </div>
  );
}

interface PartyDraft { name: string; role: string; legal_entity: string }

function NewDeployment({ onClose }: { onClose: () => void }) {
  const toast = useToast();
  const nav = useNavigate();
  const [f, setF] = useState({
    name: '', type: 'OWN_HARDWARE', gpu_model: 'HGX B300', cooling: 'AIR', units: '64', country: 'Brazil', site_label: 'Brazil (São Paulo)',
    owner: '', target_rfs_date: '', commercial_release_date: '', purchase_total_usd: '', first_installment_pct: '40', notes: '',
  });
  const [parties, setParties] = useState<PartyDraft[]>([
    { name: 'Supermicro', role: 'MANUFACTURER', legal_entity: '' },
    { name: 'Positivo', role: 'SELLER_ASSEMBLER', legal_entity: '' },
    { name: 'Bull', role: 'INSTALLER', legal_entity: '' },
    { name: 'Ascenty', role: 'DATACENTER', legal_entity: '' },
  ]);
  const set = (k: keyof typeof f) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const own = f.type === 'OWN_HARDWARE';
  const create = useMutation({
    mutationFn: () => api.post<DeploymentDetail>('/v1/deployments', {
      name: f.name.trim(), type: f.type, gpu_model: f.gpu_model.trim(), cooling: f.cooling || null, units: Number(f.units),
      country: f.country.trim() || null, site_label: f.site_label.trim(), owner: f.owner.trim() || null,
      target_rfs_date: f.target_rfs_date || null, commercial_release_date: f.commercial_release_date || null,
      purchase_total_usd: own && f.purchase_total_usd ? f.purchase_total_usd : null, first_installment_pct: f.first_installment_pct || '40',
      notes: f.notes.trim() || null,
      parties: parties.filter((p) => p.name.trim()).map((p) => ({ name: p.name.trim(), role: p.role, legal_entity: p.legal_entity.trim() || null })),
    }),
    onSuccess: (d) => { toast.success(`${d.code} created`); nav(`/deployments/${d.id}`); },
    onError: (e) => toast.error(errMessage(e, 'Could not create the deployment')),
  });
  return (
    <Modal open onClose={onClose} size="wide" title="New deployment">
      <form className="flex flex-col gap-5" onSubmit={(e: FormEvent) => { e.preventDefault(); create.mutate(); }}>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div className="sm:col-span-2"><label className="label" htmlFor="dp_name">Name</label>
            <input id="dp_name" className="input" required value={f.name} onChange={set('name')} placeholder="B300 Air · 64 servers · Brazil #1" /></div>
          <div><label className="label" htmlFor="dp_type">Type</label>
            <select id="dp_type" className="input" value={f.type} onChange={set('type')}>
              <option value="OWN_HARDWARE">Own hardware</option><option value="CLOUD_PROVIDER">Cloud provider capacity</option></select></div>
          <div><label className="label" htmlFor="dp_model">GPU model</label>
            <input id="dp_model" className="input" list="dp-models" required value={f.gpu_model} onChange={set('gpu_model')} />
            <datalist id="dp-models">{GPU_MODELS.map((m) => <option key={m} value={m} />)}</datalist></div>
          <div><label className="label" htmlFor="dp_cool">Cooling</label>
            <select id="dp_cool" className="input" value={f.cooling} onChange={set('cooling')}>
              <option value="">Automatic</option><option value="AIR">Air</option><option value="LIQUID">Liquid</option></select></div>
          <div><label className="label" htmlFor="dp_units">Servers (racks for NVL72)</label>
            <input id="dp_units" className="input" type="number" min={1} required value={f.units} onChange={set('units')} />
            <span className="text-xs text-grape-soft">8 GPUs per server</span></div>
          <div><label className="label" htmlFor="dp_country">Country</label><input id="dp_country" className="input" value={f.country} onChange={set('country')} /></div>
          <div><label className="label" htmlFor="dp_site">Location shown to sales</label>
            <input id="dp_site" className="input" required value={f.site_label} onChange={set('site_label')} /></div>
          <div><label className="label" htmlFor="dp_owner">Owner</label><input id="dp_owner" className="input" value={f.owner} onChange={set('owner')} /></div>
          <div><label className="label" htmlFor="dp_rfs">Target ready for service</label><DateInput id="dp_rfs" className="input" value={f.target_rfs_date} onChange={set('target_rfs_date')} /></div>
          <div><label className="label" htmlFor="dp_rel">Offer to sales from</label><DateInput id="dp_rel" className="input" value={f.commercial_release_date} onChange={set('commercial_release_date')} />
            <span className="text-xs text-grape-soft">Blank: not in the availability list yet</span></div>
          {own && <div><label className="label" htmlFor="dp_total">Purchase price (US$)</label>
            <input id="dp_total" className="input" type="number" min={0} step="0.01" value={f.purchase_total_usd} onChange={set('purchase_total_usd')} placeholder="51590510.51" /></div>}
          {own && <div><label className="label" htmlFor="dp_p1">First installment (%)</label>
            <input id="dp_p1" className="input" type="number" min={1} max={99} value={f.first_installment_pct} onChange={set('first_installment_pct')} /></div>}
        </div>
        <div className="flex flex-col gap-2">
          <span className="eyebrow">WHO DOES WHAT</span>
          {parties.map((p, i) => (
            <div key={i} className="grid grid-cols-1 gap-2 sm:grid-cols-[1fr_1fr_1fr_auto]">
              <input className="input" aria-label="Party name" placeholder="Name" value={p.name} onChange={(e) => setParties(parties.map((x, j) => j === i ? { ...x, name: e.target.value } : x))} />
              <select className="input" aria-label="Party role" value={p.role} onChange={(e) => setParties(parties.map((x, j) => j === i ? { ...x, role: e.target.value } : x))}>
                {PARTY_ROLES.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
              <input className="input" aria-label="Our legal entity" placeholder="Our legal entity on the contract" value={p.legal_entity}
                onChange={(e) => setParties(parties.map((x, j) => j === i ? { ...x, legal_entity: e.target.value } : x))} />
              <button type="button" className="btn-ghost px-2 text-flamingo" onClick={() => setParties(parties.filter((_, j) => j !== i))}>Remove</button>
            </div>
          ))}
          <button type="button" className="btn-ghost self-start px-3 py-1 text-sm" onClick={() => setParties([...parties, { name: '', role: 'OTHER', legal_entity: '' }])}>+ Add party</button>
        </div>
        <div><label className="label" htmlFor="dp_notes">Notes</label><textarea id="dp_notes" className="input" rows={2} value={f.notes} onChange={set('notes')} /></div>
        <div className="flex justify-end gap-3">
          <button type="button" className="btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn-primary" disabled={create.isPending}>{create.isPending ? 'Creating…' : 'Create with checklist'}</button>
        </div>
      </form>
    </Modal>
  );
}
