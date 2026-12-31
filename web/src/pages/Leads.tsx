// Leads — inbound website pricing requests, routed to Account Managers by region.
// Work a lead (contacted / qualified), reassign (managers), disqualify, or convert
// it into a PROSPECT customer (+ optional opportunity). Reads need lead.read;
// changes need lead.write. Account Managers only see leads assigned to them.
import { useMemo, useState, type FormEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { decodeClaims, getSession } from '../auth';
import { hasPermission } from '../permissions';
import OpportunityFormModal, { type OpportunityInput } from '../components/OpportunityFormModal';
import { useToast, errMessage } from '../components/toast';
import {
  SectionHeader,
  Spinner,
  ErrorState,
  EmptyState,
  DataTable,
  Badge,
  Modal,
  SearchInput,
  type BadgeTone,
  type Column,
} from '../components/ui';
import { fmtDateTime } from '../dates';

type RegStatus = 'INCOMPLETE' | 'PENDING' | 'MORE_INFO' | 'ACCEPTED' | 'DECLINED' | 'DEEMED_ACCEPTED';
type Tier = 'INTRODUCTION' | 'FULL_SUPPORT';
const REG_TONE: Record<RegStatus, BadgeTone> = {
  INCOMPLETE: 'warning', PENDING: 'cyan', MORE_INFO: 'grape', ACCEPTED: 'success', DECLINED: 'neutral', DEEMED_ACCEPTED: 'success',
};
const REG_LABEL: Record<RegStatus, string> = {
  INCOMPLETE: 'registration incomplete', PENDING: 'answer due', MORE_INFO: 'more info requested', ACCEPTED: 'accepted',
  DECLINED: 'declined', DEEMED_ACCEPTED: 'deemed accepted',
};
const TIER_LABEL: Record<Tier, string> = { INTRODUCTION: 'Introduction (3%)', FULL_SUPPORT: 'Full Support (5%)' };
const SCHEDULE_A: Array<[string, string]> = [
  ['buyer_legal_name', 'Buyer legal name'], ['buyer_country', 'Country of incorporation'], ['buyer_registration_number', 'Registration number'],
  ['ultimate_owners', 'Ultimate owner(s)'], ['decision_makers', 'Decision-makers'], ['gpu_model', 'GPU model'], ['gpu_count', 'GPUs / nodes'],
  ['term_months', 'Term (months)'], ['region', 'Region'], ['expected_start', 'Expected start'], ['intended_use', 'Intended use and end users'],
  ['discussion_status', 'Status of discussions'], ['tier_proposed', 'Fee tier proposed'], ['relationship', 'Relationship with the buyer'],
  ['confirmation', 'Partner confirmation'],
];

type LeadStatus = 'NEW' | 'CONTACTED' | 'QUALIFIED' | 'CONVERTED' | 'DISQUALIFIED';

interface Lead {
  id: string;
  submission_id: string;
  source: string;
  name: string;
  email: string;
  company: string | null;
  sku_of_interest: string | null;
  gpu_count: number | null;
  pricing_model_or_term: string | null;
  site_language: string | null;
  region: string | null;
  country: string | null;
  message: string | null;
  page_url: string | null;
  submitted_at: string | null;
  status: LeadStatus;
  assigned_rep_id: string | null;
  needs_review: boolean;
  referral_id: string | null;
  referral_pending: boolean;
  referral_registered_at: string | null;
  referral_person_name: string | null;
  referral_person_email: string | null;
  referral_registration: Record<string, string> | null;
  referral_reg_status: RegStatus | null;
  referral_due_at: string | null;
  referral_decided_at: string | null;
  referral_protection_until: string | null;
  referral_tier_proposed: Tier | null;
  referral_tier: Tier | null;
  referral_missing: string[];
  duplicate_of_id: string | null;
  disqualified_reason: string | null;
  notes: string | null;
  converted_customer_id: string | null;
  converted_opportunity_id: string | null;
  created_at: string;
}

interface Rep { id: string; name: string; type: 'AE' | 'AM' | 'FINDER'; status: 'ACTIVE' | 'INACTIVE'; lead_eligible: boolean }

interface ConvertResult {
  lead: Lead;
  customer_id: string;
  opportunity_id: string | null;
  customer_created: boolean;
}

const STATUS_TONE: Record<LeadStatus, BadgeTone> = {
  NEW: 'cyan', CONTACTED: 'grape', QUALIFIED: 'warning', CONVERTED: 'success', DISQUALIFIED: 'neutral',
};
const STATUSES: LeadStatus[] = ['NEW', 'CONTACTED', 'QUALIFIED', 'CONVERTED', 'DISQUALIFIED'];

// Mirrors the backend's "privileged" roles (can see all leads and reassign).
function isManager(): boolean {
  const session = getSession();
  if (!session?.idToken) return false;
  try {
    const groups = decodeClaims(session.idToken).groups ?? [];
    return groups.some((g) => g === 'SUPER_ADMIN' || g === 'SALES_MANAGER');
  } catch {
    return false;
  }
}

const place = (l: Lead) => [l.region, l.country].filter(Boolean).join(' · ') || '—';
const when = (iso: string) => fmtDateTime(iso);

export default function Leads() {
  const qc = useQueryClient();
  const canWrite = hasPermission('lead.write');
  const manager = isManager();
  const [statusFilter, setStatusFilter] = useState<LeadStatus | ''>('');
  const [reviewOnly, setReviewOnly] = useState(false);
  const [referralToConfirm, setReferralToConfirm] = useState(false);
  const [search, setSearch] = useState('');
  const [openId, setOpenId] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);

  const reps = useQuery({ queryKey: ['eco-reps'], queryFn: () => api.get<Rep[]>('/v1/economics/reps?limit=500') });
  const repName = useMemo(() => Object.fromEntries((reps.data ?? []).map((r) => [r.id, r.name])), [reps.data]);

  const leads = useQuery({
    queryKey: ['leads', statusFilter, reviewOnly, referralToConfirm, search],
    queryFn: () => {
      const p = new URLSearchParams({ limit: '200' });
      if (statusFilter) p.set('status', statusFilter);
      if (reviewOnly) p.set('needs_review', 'true');
      if (referralToConfirm) p.set('referral_pending', 'true');
      if (search.trim()) p.set('q', search.trim());
      return api.get<Lead[]>(`/v1/leads?${p.toString()}`);
    },
  });

  const partners = (reps.data ?? []).filter((r) => r.type === 'FINDER' && r.status === 'ACTIVE');
  const open = (leads.data ?? []).find((l) => l.id === openId) ?? null;
  const refresh = () => qc.invalidateQueries({ queryKey: ['leads'] });

  const toast = useToast();
  const [editingLead, setEditingLead] = useState<Lead | null>(null);
  const removeLead = useMutation({
    mutationFn: (id: string) => api.del(`/v1/leads/${id}`),
    onSuccess: () => { toast.success('Lead deleted'); refresh(); },
    onError: (e) => toast.error(errMessage(e, 'Could not delete the lead')),
  });

  const newCount = (leads.data ?? []).filter((l) => l.status === 'NEW').length;

  const columns: Array<Column<Lead>> = [
    { key: 'received', header: 'Received', render: (l) => <span className="text-xs text-grape-soft">{when(l.created_at)}</span> },
    {
      key: 'who', header: 'Lead',
      render: (l) => (
        <div className="flex flex-col">
          <span className="font-medium text-white">{l.name}</span>
          <span className="text-xs text-grape-soft">{l.company ? `${l.company} · ` : ''}{l.email}</span>
          {l.referral_pending ? <span className="mt-0.5"><Badge tone="warning">referral: confirm partner</Badge></span>
            : l.referral_id ? <span className="mt-0.5 flex flex-wrap gap-1"><Badge tone="cyan">referral · {repName[l.referral_id] ?? 'partner'}</Badge>
              {l.referral_reg_status && <Badge tone={REG_TONE[l.referral_reg_status]}>{REG_LABEL[l.referral_reg_status]}</Badge>}</span> : null}
        </div>
      ),
    },
    {
      key: 'region', header: 'Region',
      render: (l) => (
        <div className="flex items-center gap-2">
          <span>{place(l)}</span>
          {l.needs_review && <Badge tone="warning">review</Badge>}
        </div>
      ),
    },
    {
      key: 'request', header: 'Request',
      render: (l) => (
        <span className="text-xs text-grape-soft">
          {[l.sku_of_interest, l.gpu_count ? `${l.gpu_count} GPUs` : null, l.pricing_model_or_term].filter(Boolean).join(' · ') || '—'}
        </span>
      ),
    },
    { key: 'am', header: 'Account Manager', render: (l) => (l.assigned_rep_id ? repName[l.assigned_rep_id] ?? '—' : <span className="text-flamingo">Unassigned</span>) },
    {
      key: 'status', header: 'Status',
      render: (l) => (
        <div className="flex items-center gap-2">
          <Badge tone={STATUS_TONE[l.status]}>{l.status}</Badge>
          {l.duplicate_of_id && <Badge tone="grape">repeat</Badge>}
        </div>
      ),
    },
    {
      key: 'actions', header: '', className: 'text-right',
      render: (l) => (
        <div className="flex justify-end gap-1.5">
          <button type="button" className="btn-ghost px-2.5 py-1 text-xs" onClick={() => setOpenId(l.id)}>Open</button>
          {canWrite && (
            <button type="button" className="btn-ghost px-2.5 py-1 text-xs" data-testid="lead-row-edit" onClick={() => setEditingLead(l)}>Edit</button>
          )}
          {canWrite && l.status !== 'CONVERTED' && (
            <button type="button" className="btn-ghost px-2.5 py-1 text-xs text-flamingo" data-testid="lead-row-delete" disabled={removeLead.isPending}
              onClick={() => {
                if (confirm(`Delete the lead ${l.name}? Emails kept on it that came from the Email tab go back to the queue; the others are removed. This cannot be undone.`)) removeLead.mutate(l.id);
              }}>Delete</button>
          )}
        </div>
      ),
    },
  ];

  return (
    <div className="flex flex-col gap-6">
      <SectionHeader
        eyebrow="SALES · INBOUND"
        title="Leads"
        description="Pricing requests from the website, routed to an Account Manager by region. Work them here, then convert qualified ones into a customer."
      />

      <div className="flex flex-wrap items-center gap-3">
        <SearchInput value={search} onChange={setSearch} placeholder="Search name, email, company…" />
        <select className="input max-w-[180px]" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value as LeadStatus | '')}>
          <option value="">All statuses</option>
          {STATUSES.map((s) => <option key={s} value={s}>{s}</option>)}
        </select>
        <label className="flex items-center gap-2 text-sm text-grape-soft">
          <input type="checkbox" checked={reviewOnly} onChange={(e) => setReviewOnly(e.target.checked)} />
          Needs review only
        </label>
        <label className="flex items-center gap-2 text-sm text-grape-soft">
          <input type="checkbox" data-testid="lead-referral-pending" checked={referralToConfirm} onChange={(e) => setReferralToConfirm(e.target.checked)} />
          Referral to confirm
        </label>
        {newCount > 0 && <Badge tone="cyan">{newCount} new</Badge>}
        {canWrite && (
          <button type="button" className="btn-primary ml-auto" onClick={() => setCreating(true)}>
            + New lead
          </button>
        )}
      </div>

      {leads.isLoading ? (
        <Spinner label="Loading leads…" />
      ) : leads.isError ? (
        <ErrorState error={leads.error} />
      ) : (
        <DataTable
          columns={columns}
          rows={leads.data ?? []}
          rowKey={(l) => l.id}
          empty={<EmptyState title="No leads" hint="Website pricing requests appear here automatically. You can also add one with “New lead”." />}
        />
      )}

      {editingLead && (
        <EditLeadModal lead={editingLead} onClose={() => setEditingLead(null)} onSaved={() => { setEditingLead(null); refresh(); }} />
      )}

      {creating && (
        <NewLeadModal
          ams={(reps.data ?? []).filter((r) => r.lead_eligible && r.status === 'ACTIVE')}
          partners={partners}
          manager={manager}
          onClose={() => setCreating(false)}
          onCreated={(l) => { setCreating(false); refresh(); setOpenId(l.id); }}
        />
      )}

      {open && (
        <LeadModal
          lead={open}
          repName={repName}
          partners={partners}
          ams={(reps.data ?? []).filter((r) => r.lead_eligible && r.status === 'ACTIVE')}
          canWrite={canWrite}
          manager={manager}
          onClose={() => setOpenId(null)}
          onChanged={refresh}
        />
      )}
    </div>
  );
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-0.5">
      <span className="label">{label}</span>
      <span className="text-sm text-white">{children || <span className="text-grape-soft">—</span>}</span>
    </div>
  );
}

const LEAD_SOURCES = ['manual', 'phone', 'event', 'referral', 'linkedin', 'direct_email', 'other'];

function NewLeadModal({
  ams, partners, manager, onClose, onCreated,
}: { ams: Rep[]; partners: Rep[]; manager: boolean; onClose: () => void; onCreated: (l: Lead) => void }) {
  const toast = useToast();
  const [form, setForm] = useState({
    name: '', email: '', company: '', source: 'manual', region: '', country: '',
    sku_of_interest: '', gpu_count: '', pricing_model_or_term: '', message: '', assigned_rep_id: '', referral_id: '',
  });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) =>
    setForm({ ...form, [k]: e.target.value });
  const orNull = (v: string) => (v.trim() ? v.trim() : null);

  const create = useMutation({
    mutationFn: () =>
      api.post<Lead>('/v1/leads', {
        name: form.name.trim(),
        email: form.email.trim(),
        company: orNull(form.company),
        source: form.source,
        region: orNull(form.region),
        country: orNull(form.country),
        sku_of_interest: orNull(form.sku_of_interest),
        gpu_count: form.gpu_count ? Number(form.gpu_count) : null,
        pricing_model_or_term: orNull(form.pricing_model_or_term),
        message: orNull(form.message),
        assigned_rep_id: manager && form.assigned_rep_id ? form.assigned_rep_id : null,
        referral_id: form.referral_id || null,
      }),
    onSuccess: (l) => { toast.success('Lead created'); onCreated(l); },
    onError: (e) => toast.error(errMessage(e, 'Could not create lead')),
  });

  return (
    <Modal open onClose={onClose} title="New lead">
      <form className="flex flex-col gap-4" onSubmit={(e: FormEvent) => { e.preventDefault(); create.mutate(); }}>
        <div className="grid grid-cols-2 gap-4">
          <div>
            <label className="label" htmlFor="nl_name">Name *</label>
            <input id="nl_name" className="input" required maxLength={255} value={form.name} onChange={set('name')} />
          </div>
          <div>
            <label className="label" htmlFor="nl_email">Email *</label>
            <input id="nl_email" className="input" type="email" required value={form.email} onChange={set('email')} />
          </div>
          <div>
            <label className="label" htmlFor="nl_company">Company</label>
            <input id="nl_company" className="input" maxLength={255} value={form.company} onChange={set('company')} />
          </div>
          <div>
            <label className="label" htmlFor="nl_source">Source</label>
            <select id="nl_source" className="input" value={form.source} onChange={set('source')}>
              {LEAD_SOURCES.map((s) => <option key={s} value={s}>{s}</option>)}
            </select>
          </div>
          <div>
            <label className="label" htmlFor="nl_region">Region</label>
            <input id="nl_region" className="input" placeholder="e.g. North America" value={form.region} onChange={set('region')} />
          </div>
          <div>
            <label className="label" htmlFor="nl_country">Country</label>
            <input id="nl_country" className="input" value={form.country} onChange={set('country')} />
          </div>
          <div>
            <label className="label" htmlFor="nl_sku">SKU of interest</label>
            <input id="nl_sku" className="input" placeholder="e.g. H100" value={form.sku_of_interest} onChange={set('sku_of_interest')} />
          </div>
          <div>
            <label className="label" htmlFor="nl_gpus">GPU count</label>
            <input id="nl_gpus" className="input" type="number" min="1" value={form.gpu_count} onChange={set('gpu_count')} />
          </div>
          <div className="col-span-2">
            <label className="label" htmlFor="nl_term">Pricing model / term</label>
            <input id="nl_term" className="input" maxLength={255} value={form.pricing_model_or_term} onChange={set('pricing_model_or_term')} />
          </div>
          <div className="col-span-2">
            <label className="label" htmlFor="nl_referral">Referred by (referral partner)</label>
            <select id="nl_referral" className="input" data-testid="lead-new-referral" value={form.referral_id} onChange={set('referral_id')}>
              <option value="">Not a referral</option>
              {partners.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
            </select>
          </div>
          {manager && (
            <div className="col-span-2">
              <label className="label" htmlFor="nl_am">Account Manager</label>
              <select id="nl_am" className="input" value={form.assigned_rep_id} onChange={set('assigned_rep_id')}>
                <option value="">{form.referral_id ? 'Next account manager in turn' : 'Auto-assign by region'}</option>
                {ams.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
              </select>
            </div>
          )}
          <div className="col-span-2">
            <label className="label" htmlFor="nl_msg">Notes / message</label>
            <textarea id="nl_msg" className="input" rows={3} maxLength={5000} value={form.message} onChange={set('message')} />
          </div>
        </div>
        {!manager && <p className="text-xs text-grape-soft">This lead will be assigned to you.</p>}
        <div className="mt-2 flex justify-end gap-3">
          <button type="button" className="btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn-primary" disabled={create.isPending}>
            {create.isPending ? 'Creating…' : 'Create lead'}
          </button>
        </div>
      </form>
    </Modal>
  );
}

function EditLeadModal({ lead, onClose, onSaved }: { lead: Lead; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [form, setForm] = useState({
    name: lead.name, email: lead.email, company: lead.company ?? '', region: lead.region ?? '', country: lead.country ?? '',
    sku_of_interest: lead.sku_of_interest ?? '', gpu_count: lead.gpu_count != null ? String(lead.gpu_count) : '',
    pricing_model_or_term: lead.pricing_model_or_term ?? '', message: lead.message ?? '',
  });
  const set = (k: keyof typeof form) => (e: { target: { value: string } }) => setForm({ ...form, [k]: e.target.value });
  const orNull = (v: string) => (v.trim() ? v.trim() : null);
  const save = useMutation({
    mutationFn: () => api.patch<Lead>(`/v1/leads/${lead.id}`, {
      name: form.name.trim(), email: form.email.trim(), company: orNull(form.company), region: orNull(form.region), country: orNull(form.country),
      sku_of_interest: orNull(form.sku_of_interest), gpu_count: form.gpu_count ? Number(form.gpu_count) : null,
      pricing_model_or_term: orNull(form.pricing_model_or_term), message: orNull(form.message),
    }),
    onSuccess: () => { toast.success('Lead saved'); onSaved(); },
    onError: (e) => toast.error(errMessage(e, 'Could not save the lead')),
  });
  return (
    <Modal open onClose={onClose} title={`Edit lead · ${lead.name}`}>
      <form className="flex flex-col gap-4" onSubmit={(e: FormEvent) => { e.preventDefault(); save.mutate(); }}>
        <div className="grid grid-cols-2 gap-4">
          <div><label className="label" htmlFor="el_name">Name *</label><input id="el_name" className="input" required maxLength={255} value={form.name} onChange={set('name')} /></div>
          <div><label className="label" htmlFor="el_email">Email *</label><input id="el_email" className="input" type="email" required value={form.email} onChange={set('email')} /></div>
          <div><label className="label" htmlFor="el_company">Company</label><input id="el_company" className="input" maxLength={255} value={form.company} onChange={set('company')} /></div>
          <div><label className="label" htmlFor="el_region">Region</label><input id="el_region" className="input" value={form.region} onChange={set('region')} /></div>
          <div><label className="label" htmlFor="el_country">Country</label><input id="el_country" className="input" value={form.country} onChange={set('country')} /></div>
          <div><label className="label" htmlFor="el_sku">SKU of interest</label><input id="el_sku" className="input" value={form.sku_of_interest} onChange={set('sku_of_interest')} /></div>
          <div><label className="label" htmlFor="el_gpus">GPU count</label><input id="el_gpus" className="input" type="number" min="1" value={form.gpu_count} onChange={set('gpu_count')} /></div>
          <div><label className="label" htmlFor="el_term">Pricing model / term</label><input id="el_term" className="input" maxLength={255} value={form.pricing_model_or_term} onChange={set('pricing_model_or_term')} /></div>
          <div className="col-span-2"><label className="label" htmlFor="el_msg">Message</label><textarea id="el_msg" className="input" rows={3} maxLength={5000} value={form.message} onChange={set('message')} /></div>
        </div>
        <div className="mt-2 flex justify-end gap-3">
          <button type="button" className="btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn-primary" data-testid="lead-edit-save" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save'}</button>
        </div>
      </form>
    </Modal>
  );
}

function LeadModal({
  lead, repName, ams, partners, canWrite, manager, onClose, onChanged,
}: {
  lead: Lead; repName: Record<string, string>; ams: Rep[]; partners: Rep[]; canWrite: boolean; manager: boolean;
  onClose: () => void; onChanged: () => void;
}) {
  const toast = useToast();
  const navigate = useNavigate();
  const [notes, setNotes] = useState(lead.notes ?? '');
  const [converting, setConverting] = useState(false);
  const [editing, setEditing] = useState(false);
  const [rememberSender, setRememberSender] = useState(true);
  // Customer the "new opportunity" form is open for (set once the lead is a customer).
  const [oppForCustomer, setOppForCustomer] = useState<string | null>(null);
  // True when the customer was just created from this lead: go to it once the form closes.
  const [goToCustomer, setGoToCustomer] = useState(false);
  const closed = lead.status === 'CONVERTED';
  const where = place(lead);
  // What the lead already tells us, so the form starts filled in.
  const oppDefaults: Partial<OpportunityInput> = {
    short_name: lead.company ?? lead.name,
    ...(lead.sku_of_interest ? { gpu_model: lead.sku_of_interest } : {}),
    ...(lead.gpu_count ? { quantity: lead.gpu_count } : {}),
    ...(where !== '—' ? { region: where } : {}),
    next_action: 'Follow up with the lead',
    ...(lead.referral_id ? { referral_id: lead.referral_id } : {}),
  };

  const patch = useMutation({
    mutationFn: (body: Record<string, unknown>) => api.patch<Lead>(`/v1/leads/${lead.id}`, body),
    onSuccess: () => { onChanged(); toast.success('Lead updated'); },
    onError: (e) => toast.error(errMessage(e, 'Could not update lead')),
  });
  const disqualify = useMutation({
    mutationFn: (reason: string) => api.post<Lead>(`/v1/leads/${lead.id}/disqualify`, { reason }),
    onSuccess: () => { onChanged(); toast.success('Lead disqualified'); },
    onError: (e) => toast.error(errMessage(e, 'Could not disqualify lead')),
  });

  const decide = useMutation({
    mutationFn: (v: { decision: 'accept' | 'decline' | 'more_info'; tier?: Tier; note?: string }) =>
      api.post<Lead>(`/v1/leads/${lead.id}/referral/decision`, v),
    onSuccess: () => { onChanged(); toast.success('Registration updated. The partner was told by email.'); },
    onError: (e) => toast.error(errMessage(e, 'Could not update the registration')),
  });
  function ask(decision: 'decline' | 'more_info') {
    const note = prompt(decision === 'decline' ? 'Reason for declining (sent to the partner, optional):' : 'What do you need from the partner? (sent by email)');
    if (note === null) return;
    decide.mutate({ decision, note: note.trim() || undefined });
  }

  const remove = useMutation({
    mutationFn: () => api.del(`/v1/leads/${lead.id}`),
    onSuccess: () => { toast.success('Lead deleted'); onChanged(); onClose(); },
    onError: (e) => toast.error(errMessage(e, 'Could not delete the lead')),
  });
  function doDelete() {
    if (confirm(`Delete the lead ${lead.name}? Emails kept on it that came from the Email tab go back to the queue; the others are removed. This cannot be undone.`)) remove.mutate();
  }

  function doDisqualify() {
    const reason = prompt('Reason for disqualifying this lead:');
    if (reason && reason.trim()) disqualify.mutate(reason.trim());
  }

  return (
    <>
      <Modal open onClose={onClose} title={`${lead.name}${lead.company ? ` · ${lead.company}` : ''}`}>
        <div className="flex max-h-[70vh] flex-col gap-4 overflow-y-auto pr-1">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={STATUS_TONE[lead.status]}>{lead.status}</Badge>
            {lead.needs_review && <Badge tone="warning">needs review</Badge>}
            {lead.duplicate_of_id && <Badge tone="grape">repeat inquiry</Badge>}
          </div>

          <div className="grid grid-cols-2 gap-4">
            <Field label="Email"><a className="text-cyan" href={`mailto:${lead.email}`}>{lead.email}</a></Field>
            <Field label="Region">{place(lead) === '—' ? '' : place(lead)}</Field>
            <Field label="SKU of interest">{lead.sku_of_interest}</Field>
            <Field label="GPU count">{lead.gpu_count}</Field>
            <Field label="Pricing model / term">{lead.pricing_model_or_term}</Field>
            <Field label="Site language">{lead.site_language}</Field>
            <Field label="Received">{when(lead.created_at)}</Field>
            <Field label="Account Manager">{lead.assigned_rep_id ? repName[lead.assigned_rep_id] : 'Unassigned'}</Field>
            {(lead.referral_id || lead.referral_pending) && (
              <Field label="Referred by">
                {lead.referral_id ? repName[lead.referral_id] ?? 'Partner' : 'Partner to confirm'}
                {lead.referral_registered_at ? ` · registered ${when(lead.referral_registered_at)}` : ''}
              </Field>
            )}
          </div>
          {manager && !closed && (lead.referral_pending || lead.referral_id) && (
            <div className="rounded-xl border border-white/5 bg-white/5 p-3">
              <label className="label" htmlFor="lead_referral">{lead.referral_pending ? 'Confirm the referral partner' : 'Referral partner'}</label>
              <select id="lead_referral" className="input" data-testid="lead-referral-select" value={lead.referral_id ?? ''}
                onChange={(e) => patch.mutate({ referral_id: e.target.value || null, remember_sender: rememberSender })}>
                <option value="">{lead.referral_pending ? 'Select the partner…' : 'No partner'}</option>
                {partners.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
              </select>
              <label className="mt-2 flex items-center gap-2 text-xs text-grape-soft">
                <input type="checkbox" checked={rememberSender} onChange={(e) => setRememberSender(e.target.checked)} />
                Remember the sender of this email for this partner
              </label>
            </div>
          )}

          {lead.referral_reg_status && (
            <div className="rounded-xl border border-white/5 bg-white/5 p-3" data-testid="lead-registration">
              <div className="flex flex-wrap items-center gap-2">
                <span className="label">Partner registration</span>
                <Badge tone={REG_TONE[lead.referral_reg_status]}>{REG_LABEL[lead.referral_reg_status]}</Badge>
                {lead.referral_tier && <Badge tone="success">{TIER_LABEL[lead.referral_tier]}</Badge>}
              </div>
              <div className="mt-2 grid grid-cols-1 gap-x-6 gap-y-1 text-xs text-grape-soft sm:grid-cols-2">
                <span>Made by: <span className="text-white">{lead.referral_person_name || lead.referral_person_email || '—'}</span>{lead.referral_person_email && lead.referral_person_name ? ` <${lead.referral_person_email}>` : ''}</span>
                {lead.referral_tier_proposed && <span>Tier proposed: <span className="text-white">{TIER_LABEL[lead.referral_tier_proposed]}</span></span>}
                {lead.referral_due_at && <span>Answer due: <span className="text-white" data-testid="lead-reg-due">{fmtDateTime(lead.referral_due_at)}</span> (silence = accepted at 3%)</span>}
                {lead.referral_protection_until && <span>Protected until: <span className="text-white">{fmtDateTime(lead.referral_protection_until)}</span></span>}
              </div>
              {lead.referral_missing.length > 0 && (
                <p className="mt-2 text-xs text-flamingo">Missing from the registration: {lead.referral_missing.join('; ')}</p>
              )}
              {lead.referral_registration && (
                <details className="mt-2">
                  <summary className="cursor-pointer text-xs text-cyan">Schedule A answers</summary>
                  <dl className="mt-2 grid grid-cols-1 gap-1 text-xs sm:grid-cols-2">
                    {SCHEDULE_A.filter(([k]) => lead.referral_registration?.[k]).map(([k, label]) => (
                      <div key={k}><dt className="text-grape-soft">{label}</dt><dd className="whitespace-pre-wrap text-white">{lead.referral_registration?.[k]}</dd></div>
                    ))}
                  </dl>
                </details>
              )}
              {canWrite && !closed && !['DECLINED'].includes(lead.referral_reg_status) && (
                <div className="mt-3 flex flex-wrap gap-2">
                  {lead.referral_reg_status !== 'INCOMPLETE' && lead.referral_reg_status !== 'ACCEPTED' && (
                    <button type="button" className="btn-primary px-3 py-1 text-xs" data-testid="reg-accept-3" disabled={decide.isPending}
                      onClick={() => decide.mutate({ decision: 'accept', tier: 'INTRODUCTION' })}>Accept · Introduction 3%</button>
                  )}
                  {manager && lead.referral_reg_status !== 'INCOMPLETE' && lead.referral_tier !== 'FULL_SUPPORT' && (
                    <button type="button" className="btn-primary px-3 py-1 text-xs" data-testid="reg-accept-5" disabled={decide.isPending}
                      onClick={() => decide.mutate({ decision: 'accept', tier: 'FULL_SUPPORT' })}>Accept · Full Support 5%</button>
                  )}
                  {!['ACCEPTED', 'DEEMED_ACCEPTED'].includes(lead.referral_reg_status) && (
                    <>
                      <button type="button" className="btn-ghost px-3 py-1 text-xs" data-testid="reg-more" disabled={decide.isPending} onClick={() => ask('more_info')}>Ask for more information</button>
                      <button type="button" className="btn-ghost px-3 py-1 text-xs text-flamingo" data-testid="reg-decline" disabled={decide.isPending} onClick={() => ask('decline')}>Decline</button>
                    </>
                  )}
                </div>
              )}
            </div>
          )}

          <div className="flex flex-col gap-1">
            <span className="label">Message</span>
            <p className="whitespace-pre-wrap rounded-xl border border-white/5 bg-white/5 p-3 text-sm text-white">
              {lead.message || <span className="text-grape-soft">No message.</span>}
            </p>
          </div>

          <LeadEmails leadId={lead.id} />

          {lead.disqualified_reason && (
            <Field label="Disqualified because">{lead.disqualified_reason}</Field>
          )}
          {lead.converted_customer_id && (
            <div className="flex gap-3">
              <button type="button" className="btn-ghost" onClick={() => navigate(`/customers/${lead.converted_customer_id}`)}>Open customer →</button>
              {lead.converted_opportunity_id && (
                <button type="button" className="btn-ghost" onClick={() => navigate(`/opportunities/${lead.converted_opportunity_id}`)}>Open opportunity →</button>
              )}
              {canWrite && (
                <button type="button" className="btn-primary" data-testid="lead-add-opportunity"
                  onClick={() => setOppForCustomer(lead.converted_customer_id)}>+ Add opportunity</button>
              )}
            </div>
          )}

          {canWrite && !closed && (
            <>
              {manager && (
                <div>
                  <label className="label" htmlFor="lead_am">Reassign Account Manager</label>
                  <select id="lead_am" className="input" value={lead.assigned_rep_id ?? ''}
                    onChange={(e) => e.target.value && patch.mutate({ assigned_rep_id: e.target.value })}>
                    <option value="">{lead.assigned_rep_id ? '—' : 'Select…'}</option>
                    {ams.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}
                  </select>
                </div>
              )}
              <div>
                <label className="label" htmlFor="lead_notes">Notes</label>
                <textarea id="lead_notes" className="input" rows={3} value={notes} onChange={(e) => setNotes(e.target.value)} />
                <div className="mt-2 flex justify-end">
                  <button type="button" className="btn-ghost px-3 py-1 text-xs" disabled={patch.isPending || notes === (lead.notes ?? '')}
                    onClick={() => patch.mutate({ notes })}>Save notes</button>
                </div>
              </div>
              <div className="flex flex-wrap justify-between gap-2 border-t border-white/5 pt-4">
                <div className="flex flex-wrap gap-2">
                  <button type="button" className="btn-ghost" data-testid="lead-edit" onClick={() => setEditing(true)}>Edit</button>
                  <button type="button" className="btn-ghost text-flamingo" data-testid="lead-delete" disabled={remove.isPending} onClick={doDelete}>Delete</button>
                  {lead.status === 'DISQUALIFIED' && (
                    <button type="button" className="btn-ghost" onClick={() => patch.mutate({ status: 'NEW' })}>Reopen</button>
                  )}
                  {lead.status === 'NEW' && (
                    <button type="button" className="btn-ghost" onClick={() => patch.mutate({ status: 'CONTACTED' })}>Mark contacted</button>
                  )}
                  {(lead.status === 'NEW' || lead.status === 'CONTACTED') && (
                    <button type="button" className="btn-ghost" onClick={() => patch.mutate({ status: 'QUALIFIED' })}>Mark qualified</button>
                  )}
                  {lead.status !== 'DISQUALIFIED' && (
                    <button type="button" className="btn-ghost text-flamingo" onClick={doDisqualify}>Disqualify</button>
                  )}
                </div>
                <div className="flex flex-wrap gap-2">
                  <button type="button" className="btn-ghost" onClick={() => setConverting(true)}>Convert to customer</button>
                  {lead.status !== 'DISQUALIFIED' && (
                    <button type="button" className="btn-primary" data-testid="lead-add-opportunity"
                      onClick={() => setConverting(true)}>+ Add opportunity</button>
                  )}
                </div>
              </div>
            </>
          )}
        </div>
      </Modal>

      {editing && <EditLeadModal lead={lead} onClose={() => setEditing(false)} onSaved={() => { setEditing(false); onChanged(); }} />}
      {converting && (
        <ConvertModal
          lead={lead}
          onClose={() => setConverting(false)}
          onDone={(r, addOpportunity) => {
            setConverting(false);
            onChanged();
            toast.success(r.customer_created ? 'Customer created' : 'Added to existing customer');
            if (addOpportunity) { setGoToCustomer(true); setOppForCustomer(r.customer_id); }
            else navigate(`/customers/${r.customer_id}`);
          }}
        />
      )}

      <OpportunityFormModal
        open={oppForCustomer !== null}
        onClose={() => {
          // Leave the lead for the customer, whether the deal was saved or skipped.
          const id = oppForCustomer;
          setOppForCustomer(null);
          if (id && goToCustomer) navigate(`/customers/${id}`);
          setGoToCustomer(false);
        }}
        customerId={oppForCustomer ?? undefined}
        defaults={oppDefaults}
      />
    </>
  );
}

interface LeadEmailRow { id: string; direction: 'IN' | 'OUT'; from_addr: string; subject: string; body_text: string | null; sent_at: string }

// Emails exchanged with the lead (they follow it automatically; on conversion they move to the customer).
function LeadEmails({ leadId }: { leadId: string }) {
  const q = useQuery({ queryKey: ['lead-emails', leadId], queryFn: () => api.get<LeadEmailRow[]>(`/v1/leads/${leadId}/emails`) });
  const [open, setOpen] = useState<string | null>(null);
  const rows = q.data ?? [];
  if (!rows.length) return null;
  return (
    <div className="flex flex-col gap-2" data-testid="lead-emails">
      <span className="label">Emails ({rows.length})</span>
      {rows.map((m) => (
        <div key={m.id} className="rounded-xl border border-white/5 bg-white/5 p-3 text-sm">
          <button type="button" className="flex w-full items-center justify-between gap-3 text-left" onClick={() => setOpen(open === m.id ? null : m.id)}>
            <span className="text-white">{m.subject}</span>
            <span className="shrink-0 text-xs text-grape-soft">{m.direction === 'IN' ? 'Received' : 'Sent'} · {when(m.sent_at)}</span>
          </button>
          {open === m.id && <pre className="mt-2 max-h-60 overflow-auto whitespace-pre-wrap text-xs text-grape-soft">{m.body_text || '(no text)'}</pre>}
        </div>
      ))}
    </div>
  );
}

function ConvertModal({ lead, onClose, onDone }: { lead: Lead; onClose: () => void; onDone: (r: ConvertResult, addOpportunity: boolean) => void }) {
  const toast = useToast();
  const [customerName, setCustomerName] = useState(lead.company ?? lead.name);
  const [addOpportunity, setAddOpportunity] = useState(true);

  const convert = useMutation({
    mutationFn: () => api.post<ConvertResult>(`/v1/leads/${lead.id}/convert`, { customer_name: customerName || null, create_opportunity: false }),
    onSuccess: (r) => onDone(r, addOpportunity),
    onError: (e) => toast.error(errMessage(e, 'Could not convert lead')),
  });

  return (
    <Modal open onClose={onClose} title="Convert to customer">
      <form className="flex flex-col gap-4" onSubmit={(e: FormEvent) => { e.preventDefault(); convert.mutate(); }}>
        <p className="text-sm text-grape-soft">
          Creates a PROSPECT customer (or adds {lead.name} to an existing one with the same name), a contact, and logs the
          website request as an email activity.
        </p>
        <div>
          <label className="label" htmlFor="cv_name">Customer name</label>
          <input id="cv_name" className="input" required value={customerName}
            onChange={(e) => setCustomerName(e.target.value)} />
        </div>
        <label className="flex items-center gap-2 text-sm text-white">
          <input type="checkbox" id="cv_opp" checked={addOpportunity} onChange={(e) => setAddOpportunity(e.target.checked)} />
          Then add an opportunity (opens the full form, filled in from the lead)
        </label>
        <div className="mt-2 flex justify-end gap-3">
          <button type="button" className="btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn-primary" disabled={convert.isPending}>
            {convert.isPending ? 'Converting…' : addOpportunity ? 'Convert and add opportunity' : 'Convert'}
          </button>
        </div>
      </form>
    </Modal>
  );
}
