// Create / edit opportunity form, used on the Sales pipeline, on a customer and on a lead,
// so a deal can be opened wherever the person is working. The new deal appears on the
// pipeline board at the stage chosen here.
import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { decodeClaims, getSession } from '../auth';
import { GPU_MODELS, COMMERCIAL_MODELS } from '../constants';
import {
  ESCROW_STAGES, MACRO_STAGES, STAGE_HINT, STAGE_LABEL, STAGE_PROBABILITY, type SalesStage,
} from '../salesStages';
import { Badge, ErrorState, Modal, Spinner, type BadgeTone } from './ui';
import { useToast, errMessage } from './toast';
import AvailabilityLinePicker from './AvailabilityLinePicker';
import { COMMITTED_STAGES } from '../salesStages';
import DateInput from './DateInput';
import { hasPermission } from '../permissions';
import {
  findRate, GPUS_PER_SERVER, HOURS_PER_MONTH, MIN_ORDER_GPUS, MIN_ORDER_SERVERS, rateOptions, type RateRow,
} from '../ratecard';

type AvailabilityStatus = 'AVAILABLE' | 'PARTIALLY_AVAILABLE' | 'UNAVAILABLE';

const AVAIL_TONE: Record<AvailabilityStatus, BadgeTone> = {
  AVAILABLE: 'success',
  PARTIALLY_AVAILABLE: 'warning',
  UNAVAILABLE: 'flamingo',
};

const num = (v: number): string => v.toLocaleString('en-US');

/** Signed-in user's identity, for pre-filling the account-owner field. */
function currentUserOwner(): { name: string | null; email: string | null; sub: string | null } {
  const session = getSession();
  if (!session?.idToken) return { name: null, email: null, sub: null };
  try {
    const claims = decodeClaims(session.idToken);
    return {
      name: claims.name ?? claims.email ?? null,
      email: claims.email ?? null,
      sub: claims.sub ?? null,
    };
  } catch {
    return { name: null, email: null, sub: null };
  }
}

export interface Opportunity {
  id: string;
  customer_id: string;
  short_name: string | null;
  created_at: string;
  gpu_model: string;
  sku_id: string | null;
  quantity: number;
  expected_start: string | null;
  duration_months: number;
  commercial_model: string;
  expected_mrr: string | number;
  probability: number;
  sales_stage: SalesStage;
  account_owner: string | null;
  account_owner_email: string | null;
  account_owner_sub: string | null;
  region: string | null;
  assigned_to: string | null;
  next_action: string | null;
  escrow_required: boolean;
  upfront_pct: string | number | null;
  node_spec: string | null;
  payment_structure: string | null;
  first_delivery_date: string | null;
  latest_delivery_date: string | null;
  availability_offer_id?: string | null;
  committed_qty?: number | null;
  msa_date?: string | null;
  ae_id?: string | null; am_id?: string | null; referral_id?: string | null;
  price_per_gpu_hour?: string | number | null; price_status?: 'PENDING' | 'APPROVED' | null;
  payment_status?: 'UNPAID' | 'PARTIAL' | 'PAID'; paid_amount?: string | number | null; paid_date?: string | null;
  min_order_status?: 'PENDING' | 'APPROVED' | null;
  min_order_approved_by?: string | null;
}

export interface OpportunityInput {
  customer_id: string;
  short_name: string;
  gpu_model: string;
  quantity: number;
  expected_start: string | null;
  duration_months: number;
  commercial_model: string;
  expected_mrr: number;
  probability: number;
  sales_stage: SalesStage;
  account_owner: string | null;
  account_owner_email: string | null;
  account_owner_sub: string | null;
  region: string;
  assigned_to: string;
  next_action: string;
  escrow_required: boolean;
  upfront_pct: string;
  node_spec: string;
  payment_structure: string;
  first_delivery_date: string | null;
  latest_delivery_date: string | null;
  msa_date: string | null;
  ae_id: string; am_id: string; referral_id: string;
  price_per_gpu_hour: string;
  payment_status: 'UNPAID' | 'PARTIAL' | 'PAID'; paid_amount: string; paid_date: string | null;
}

interface CapacityCheck {
  gpu_model: string;
  requested: number;
  available: number;
  gap: number;
  incoming: number;
  status: AvailabilityStatus;
  listed_now: number;
  listed_later: number;
  listed: Array<{ site: string; supplier: string | null; gpu_model: string; cooling: string | null; available_from: string | null; gpus: number; racks: number | null }>;
}

const listedWhen = (d: string | null) => {
  if (!d) return 'now';
  const [y, m] = d.split('-');
  return new Date(Number(y), Number(m) - 1, 1).toLocaleDateString('en-US', { month: 'short', year: 'numeric' });
};

const today = (): string => new Date().toISOString().slice(0, 10);

/** Mirrors drive.service.opportunity_folder_name: YYYY-MM-<short name> (creation month). */
export function driveFolder(createdAt: string | undefined, shortName: string, gpuModel: string, qty: number): string {
  const d = createdAt ? new Date(createdAt) : new Date();
  const label = shortName.trim() || `${gpuModel}-${qty}`;
  const ym = `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`;
  return `${ym}-${label.replace(/\s*[\\/]+\s*/g, ' - ').replace(/\s+/g, ' ')}`;
}

/** Default win probability for a stage; ON_HOLD has none (a hold keeps the current one). */
export const stageProb = (s: SalesStage, current = 0): number => (s === 'ON_HOLD' ? current : STAGE_PROBABILITY[s]);

export function emptyOpportunity(stage: SalesStage = 'NEW_LEAD'): OpportunityInput {
  return {
    customer_id: '',
    short_name: '',
    gpu_model: 'H200',
    quantity: 8,
    expected_start: today(),
    duration_months: 12,
    commercial_model: 'GPU_MONTHLY',
    expected_mrr: 0,
    msa_date: null, ae_id: '', am_id: '', referral_id: '', price_per_gpu_hour: '',
    payment_status: 'UNPAID', paid_amount: '', paid_date: null,
    probability: stageProb(stage),
    sales_stage: stage,
    account_owner: currentUserOwner().name,
    account_owner_email: currentUserOwner().email,
    account_owner_sub: currentUserOwner().sub,
    region: '',
    assigned_to: '',
    next_action: '',
    escrow_required: true,
    upfront_pct: '',
    node_spec: '',
    payment_structure: '',
    first_delivery_date: null,
    latest_delivery_date: null,
  };
}


export interface OpportunityFormProps {
  open: boolean;
  onClose: () => void;
  /** Edit this opportunity; omit to create a new one. */
  editing?: Opportunity | null;
  /** Stage a new opportunity starts in (it appears in that column of the board). */
  stage?: SalesStage;
  /** Create for this customer: the customer field is filled in and locked. */
  customerId?: string;
  /** Pre-filled values for a new opportunity (e.g. from a lead). */
  defaults?: Partial<OpportunityInput>;
  onSaved?: (opportunity: Opportunity) => void;
}

interface CustomerLite { id: string; legal_name: string }

export default function OpportunityFormModal({
  open, onClose, editing = null, stage = 'NEW_LEAD', customerId, defaults, onSaved,
}: OpportunityFormProps) {
  const qc = useQueryClient();
  const toast = useToast();
  const [form, setForm] = useState<OpportunityInput>(() => emptyOpportunity(stage));
  const lockCustomer = !!customerId && !editing;
  const [lineId, setLineId] = useState<string | null>(null);

  const customersQuery = useQuery({
    queryKey: ['customers', 'lite'],
    queryFn: () => api.get<CustomerLite[]>('/v1/customers?limit=200'),
    enabled: open,
  });

  // Fill the form each time it opens.
  useEffect(() => {
    if (!open) return;
    setLineId(editing?.availability_offer_id ?? null);
    if (editing) {
      setForm({
        customer_id: editing.customer_id,
        short_name: editing.short_name ?? '',
        gpu_model: editing.gpu_model,
        quantity: editing.quantity,
        expected_start: editing.expected_start,
        duration_months: editing.duration_months,
        commercial_model: editing.commercial_model,
        expected_mrr: Number(editing.expected_mrr),
        msa_date: editing.msa_date ?? null, ae_id: editing.ae_id ?? '', am_id: editing.am_id ?? '', referral_id: editing.referral_id ?? '',
        price_per_gpu_hour: editing.price_per_gpu_hour == null ? '' : String(Number(editing.price_per_gpu_hour)),
        payment_status: editing.payment_status ?? 'UNPAID', paid_amount: editing.paid_amount == null ? '' : String(Number(editing.paid_amount)), paid_date: editing.paid_date ?? null,
        probability: editing.probability,
        sales_stage: editing.sales_stage,
        account_owner: editing.account_owner,
        account_owner_email: editing.account_owner_email,
        account_owner_sub: editing.account_owner_sub,
        region: editing.region ?? '',
        assigned_to: editing.assigned_to ?? '',
        next_action: editing.next_action ?? '',
        escrow_required: editing.escrow_required ?? true,
        upfront_pct: editing.upfront_pct === null || editing.upfront_pct === undefined ? '' : String(Number(editing.upfront_pct)),
        node_spec: editing.node_spec ?? '',
        payment_structure: editing.payment_structure ?? '',
        first_delivery_date: editing.first_delivery_date ?? null,
        latest_delivery_date: editing.latest_delivery_date ?? null,
      });
    } else {
      setForm({ ...emptyOpportunity(stage), ...defaults, customer_id: customerId ?? defaults?.customer_id ?? '' });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, editing?.id]);

  const invalidate = () => {
    qc.invalidateQueries({ queryKey: ['opportunities'] });
    qc.invalidateQueries({ queryKey: ['inventory-lanes'] });
  };

  const createMut = useMutation({
    mutationFn: (payload: OpportunityInput) => api.post<Opportunity>('/v1/sales/opportunities', payload),
    onSuccess: (o) => {
      invalidate();
      toast.success('Opportunity created. It is on the pipeline board.');
      onSaved?.(o);
      onClose();
    },
    onError: (e) => toast.error(errMessage(e, 'Could not create opportunity')),
  });

  const updateMut = useMutation({
    mutationFn: ({ id, payload }: { id: string; payload: Partial<OpportunityInput> }) =>
      api.patch<Opportunity>(`/v1/sales/opportunities/${id}`, payload),
    onSuccess: (o) => {
      invalidate();
      toast.success('Opportunity updated');
      onSaved?.(o);
      onClose();
    },
    onError: (e) => toast.error(errMessage(e, 'Could not update opportunity')),
  });

  function submitOpp(e: FormEvent) {
    e.preventDefault();
    // An empty short name is stored as "none" (the folder then uses <model>-<qty>).
    const blank = (v: string) => (v.trim() || null) as unknown as string;
    const payload = {
      ...form, short_name: blank(form.short_name), region: blank(form.region), assigned_to: blank(form.assigned_to), next_action: blank(form.next_action),
      upfront_pct: (form.upfront_pct.trim() === '' ? null : Number(form.upfront_pct)) as unknown as string,
      payment_structure: blank(form.payment_structure),
      node_spec: blank(form.node_spec),
      ae_id: (form.ae_id || null) as unknown as string, am_id: (form.am_id || null) as unknown as string, referral_id: (form.referral_id || null) as unknown as string,
      price_per_gpu_hour: (form.price_per_gpu_hour.trim() === '' ? null : Number(form.price_per_gpu_hour)) as unknown as string,
      expected_mrr: priceNum > 0 ? calcMrr : form.expected_mrr,
      msa_date: form.msa_date || null,
      payment_status: form.payment_status,
      paid_amount: (form.paid_amount.trim() === '' ? null : Number(form.paid_amount)) as unknown as string,
      paid_date: form.paid_date || null,
    };
    if (editing) updateMut.mutate({ id: editing.id, payload: { ...payload, ...(COMMITTED_STAGES.includes(form.sales_stage) || lineId !== (editing.availability_offer_id ?? null) ? { availability_offer_id: lineId } : {}) } as Partial<OpportunityInput> });
    else createMut.mutate(payload);
  }

  const isServerModel = form.commercial_model.includes('SERVER');
  const canApprove = hasPermission('user.admin');
  const rates = useQuery({ queryKey: ['pricing', 'rate-card'], queryFn: () => api.get<RateRow[]>('/v1/pricing/rate-card'), staleTime: 300_000 });
  const upfront = form.upfront_pct.trim() === '' ? null : Number(form.upfront_pct);
  const listRate = findRate(rates.data ?? [], form.gpu_model, form.duration_months, upfront);
  const rateText = rateOptions(rates.data ?? [], form.gpu_model);
  const listMrr = listRate ? Math.round(Number(listRate.price_per_gpu_hour) * form.quantity * HOURS_PER_MONTH * 100) / 100 : 0;
  // Price per GPU-hour: the MRR follows it (GPUs x price x 730 h). The availability list gives the range.
  const priceNum = Number(form.price_per_gpu_hour) || 0;
  const calcMrr = Math.round(priceNum * form.quantity * HOURS_PER_MONTH * 100) / 100;
  const range = useQuery({
    queryKey: ['price-range', form.gpu_model],
    queryFn: () => api.get<{ min_price: string | null; max_price: string | null; lines: number }>(`/v1/capacity/availability/price-range?gpu_model=${encodeURIComponent(form.gpu_model)}`),
    enabled: open && !!form.gpu_model, staleTime: 60_000,
  });
  const rMin = range.data?.min_price != null ? Number(range.data.min_price) : null;
  const rMax = range.data?.max_price != null ? Number(range.data.max_price) : null;
  const belowMin = priceNum > 0 && rMin != null && priceNum < rMin;
  // A new deal starts at the maximum price of the availability list (the rep may lower it down to the minimum).
  useEffect(() => {
    if (open && !editing && form.price_per_gpu_hour === '' && rMax != null) setForm((f) => (f.price_per_gpu_hour === '' ? { ...f, price_per_gpu_hour: String(rMax) } : f));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [rMax, open, editing?.id]);
  const people = useQuery({ queryKey: ['sales-people'], queryFn: () => api.get<Array<{ id: string; name: string; type: 'AE' | 'AM' | 'FINDER' }>>('/v1/sales/people'), enabled: open, staleTime: 60_000 });
  const ofType = (t: string) => (people.data ?? []).filter((x) => x.type === t);
  const [newRef, setNewRef] = useState<string | null>(null);
  const refMut = useMutation({
    mutationFn: (name: string) => api.post<{ id: string; name: string }>('/v1/sales/referrals', { name }),
    onSuccess: (r) => { qc.invalidateQueries({ queryKey: ['sales-people'] }); setForm((f) => ({ ...f, referral_id: r.id })); setNewRef(null); toast.success(`Referral ${r.name} registered`); },
    onError: (e) => toast.error(errMessage(e, 'Could not register the referral')),
  });
  const approvePriceMut = useMutation({
    mutationFn: () => api.post<Opportunity>(`/v1/sales/opportunities/${editing!.id}/approve-price`, {}),
    onSuccess: (o) => { invalidate(); toast.success('Price approved'); onSaved?.(o); onClose(); },
    onError: (e) => toast.error(errMessage(e, 'Could not approve')),
  });
  const approveMut = useMutation({
    mutationFn: () => api.post<Opportunity>(`/v1/sales/opportunities/${editing!.id}/approve-minimum`, {}),
    onSuccess: (o) => { invalidate(); toast.success('Order approved'); onSaved?.(o); onClose(); },
    onError: (e) => toast.error(errMessage(e, 'Could not approve')),
  });

  return (
      <Modal open={open} onClose={onClose} size="wide" title={editing ? 'Edit Opportunity' : 'New Opportunity'}>
        <form className="flex flex-col gap-5" onSubmit={submitOpp}>
          <div className="grid grid-cols-1 gap-x-8 gap-y-4 lg:grid-cols-2">
            {/* Left: what is being sold */}
            <div className="flex min-w-0 flex-col gap-4">
              <span className="eyebrow">THE DEAL</span>
          <div>
            <label className="label" htmlFor="opp_customer">Customer</label>
            <select
              id="opp_customer"
              className="input"
              required
              disabled={lockCustomer}
              value={form.customer_id}
              onChange={(e) => setForm({ ...form, customer_id: e.target.value })}
            >
              <option value="" disabled>
                {customersQuery.isLoading ? 'Loading…' : 'Select a customer'}
              </option>
              {customersQuery.data?.map((c) => (
                <option key={c.id} value={c.id}>{c.legal_name}</option>
              ))}
            </select>
          </div>

          <div>
            <label className="label" htmlFor="opp_short">Short name</label>
            <input id="opp_short" className="input" maxLength={60} placeholder="e.g. Foxgaroo GB200"
              value={form.short_name} onChange={(e) => setForm({ ...form, short_name: e.target.value })} />
            <p className="mt-1 text-xs text-grape-soft" data-testid="opp-folder-preview">
              Drive folder: <span className="text-white">{driveFolder(editing?.created_at, form.short_name, form.gpu_model, form.quantity)}</span>
            </p>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="label" htmlFor="opp_model">{isServerModel ? 'Server / GPU Model' : 'GPU Model'}</label>
              <input
                id="opp_model"
                className="input"
                required
                list="gpu-model-options"
                placeholder={isServerModel ? 'SERVER-8X-H200' : 'H200'}
                value={form.gpu_model}
                onChange={(e) => setForm({ ...form, gpu_model: e.target.value })}
              />
              <datalist id="gpu-model-options">
                {GPU_MODELS.map((m) => (
                  <option key={m} value={m} />
                ))}
              </datalist>
            </div>
            <div>
              <label className="label" htmlFor="opp_qty">Quantity ({isServerModel ? 'servers' : 'GPUs'})</label>
              <input
                id="opp_qty" type="number" min={GPUS_PER_SERVER} step={GPUS_PER_SERVER} className="input" required
                value={form.quantity}
                onChange={(e) => setForm({ ...form, quantity: Number(e.target.value) })}
              />
              {form.quantity % GPUS_PER_SERVER !== 0 ? (
                <p className="mt-1 text-xs text-flamingo" data-testid="qty-step-error">GPUs are sold in whole servers: use a multiple of {GPUS_PER_SERVER}.</p>
              ) : form.quantity < MIN_ORDER_GPUS ? (
                <p className="mt-1 text-xs text-amber-300" data-testid="qty-min-note">
                  Below the minimum of {MIN_ORDER_SERVERS} servers ({num(MIN_ORDER_GPUS)} GPUs).{' '}
                  {canApprove ? 'Saving it as an administrator approves it.' : 'It is saved, but an administrator must approve it before it moves past the proposal.'}
                </p>
              ) : null}
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="label" htmlFor="opp_cm">Commercial Model</label>
              <select
                id="opp_cm" className="input" required
                value={form.commercial_model}
                onChange={(e) => setForm({ ...form, commercial_model: e.target.value })}
              >
                {COMMERCIAL_MODELS.map((m) => <option key={m} value={m}>{m}</option>)}
              </select>
            </div>
            <div>
              <label className="label" htmlFor="opp_term">Duration (months)</label>
              <input
                id="opp_term" type="number" min={1} className="input" required
                value={form.duration_months}
                onChange={(e) => setForm({ ...form, duration_months: Number(e.target.value) })}
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="label" htmlFor="opp_price">Price per GPU-hour (USD)</label>
              <input id="opp_price" type="number" min={0} step="0.0001" className="input" data-testid="opp-price"
                value={form.price_per_gpu_hour} onChange={(e) => setForm({ ...form, price_per_gpu_hour: e.target.value })} />
              {(rMin != null || rMax != null) && (
                <p className="mt-1 text-xs text-grape-soft" data-testid="price-range">
                  Availability range: {rMin != null ? `min US$ ${rMin.toFixed(2)}` : ''}{rMin != null && rMax != null ? ' · ' : ''}{rMax != null ? `max US$ ${rMax.toFixed(2)}` : ''}
                  {rMax != null && priceNum !== rMax && <> · <button type="button" className="text-cyan underline" onClick={() => setForm({ ...form, price_per_gpu_hour: String(rMax) })}>use the maximum</button></>}
                </p>
              )}
              {belowMin && <p className="mt-1 text-xs text-amber-300" data-testid="below-min">Below the minimum: {canApprove ? 'saving it as an administrator approves it.' : 'it is saved, but an administrator must approve it before it moves past the proposal.'}</p>}
            </div>
            <div>
              <label className="label" htmlFor="opp_mrr">Expected MRR (USD){priceNum > 0 ? ' · calculated' : ''}</label>
              <input
                id="opp_mrr" type="number" min={0} step="0.01" className="input" required
                readOnly={priceNum > 0}
                value={priceNum > 0 ? calcMrr : form.expected_mrr}
                onChange={(e) => setForm({ ...form, expected_mrr: Number(e.target.value) })}
              />
              {priceNum > 0 && <p className="mt-1 text-xs text-grape-soft">{num(form.quantity)} GPUs × US$ {priceNum} × {HOURS_PER_MONTH} h</p>}
              {listRate ? (
                <p className="mt-1 text-xs text-grape-soft" data-testid="list-price">
                  List price <span className="text-white">US$ {Number(listRate.price_per_gpu_hour).toFixed(2)}</span> per GPU-hour
                  ({form.duration_months} mo · {Number(listRate.upfront_pct)}% upfront) = {' '}
                  <button type="button" className="text-cyan underline" onClick={() => setForm({ ...form, expected_mrr: listMrr })}>
                    apply US$ {num(listMrr)}/month
                  </button>
                </p>
              ) : rateText ? (
                <p className="mt-1 text-xs text-grape-soft" data-testid="list-price-options">
                  List price is for {rateText}. Set the duration and the upfront % to see it.
                </p>
              ) : null}
            </div>
            <div>
              <label className="label" htmlFor="opp_prob">Probability (%)</label>
              <input
                id="opp_prob" type="number" min={0} max={100} className="input" required
                value={form.probability}
                onChange={(e) => setForm({ ...form, probability: Number(e.target.value) })}
              />
            </div>
          </div>

              {/* Capacity check gate */}
              <CapacityCheckPanel gpuModel={form.gpu_model} quantity={form.quantity} />
            </div>

            {/* Right: where it is in the pipeline and who owns it */}
            <div className="flex min-w-0 flex-col gap-4">
              <span className="eyebrow">PIPELINE &amp; OWNERSHIP</span>
            <div>
              <label className="label" htmlFor="opp_stage">Stage</label>
              <select
                id="opp_stage" className="input" required
                value={form.sales_stage}
                onChange={(e) => {
                  // Picking a stage also proposes its default probability (still editable).
                  const st = e.target.value as SalesStage;
                  setForm({ ...form, sales_stage: st, probability: stageProb(st, form.probability) });
                }}
              >
                {MACRO_STAGES.map((m) => (
                  <optgroup key={m.key} label={`${m.n}. ${m.label}`}>
                    {m.stages.map((s) => (
                      <option key={s} value={s} title={STAGE_HINT[s]} disabled={!form.escrow_required && ESCROW_STAGES.includes(s)}>{STAGE_LABEL[s]}</option>
                    ))}
                  </optgroup>
                ))}
                <option value="ON_HOLD" title={STAGE_HINT.ON_HOLD}>On Hold</option>
                <option value="LOST" title={STAGE_HINT.LOST}>Lost</option>
              </select>
            </div>
            {editing && (
              <AvailabilityLinePicker opportunityId={editing.id} value={lineId} onChange={setLineId}
                autoPick={COMMITTED_STAGES.includes(form.sales_stage)}
                label={COMMITTED_STAGES.includes(form.sales_stage) ? 'Availability line (where these GPUs come from)' : 'Availability line (optional: sets the facility in the documents and the minimum price)'} />
            )}
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="label" htmlFor="opp_start">Expected Start</label>
              <DateInput
                id="opp_start" className="input"
                value={form.expected_start ?? ''}
                onChange={(e) => setForm({ ...form, expected_start: e.target.value || null })}
              />
            </div>
            <div>
              <label className="label" htmlFor="opp_owner">Account Owner</label>
              <OwnerAutocomplete
                value={form.account_owner ?? ''}
                email={form.account_owner_email}
                onChange={(name, email, sub) =>
                  setForm({
                    ...form,
                    account_owner: name || null,
                    account_owner_email: email,
                    account_owner_sub: sub,
                  })
                }
              />
            </div>
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="label" htmlFor="opp_region">Region</label>
              <input
                id="opp_region" className="input" maxLength={64} placeholder="Brazil (São Paulo)"
                value={form.region}
                onChange={(e) => setForm({ ...form, region: e.target.value })}
              />
            </div>
            <div>
              <label className="label" htmlFor="opp_assigned">Assigned to (person)</label>
              <input
                id="opp_assigned" className="input" maxLength={255} placeholder="Who is responsible now"
                value={form.assigned_to}
                onChange={(e) => setForm({ ...form, assigned_to: e.target.value })}
              />
            </div>
          </div>
          <div>
            <label className="label" htmlFor="opp_next">Next action</label>
            <input
              id="opp_next" className="input" maxLength={255} placeholder="Review MSA & Order Form"
              value={form.next_action}
              onChange={(e) => setForm({ ...form, next_action: e.target.value })}
            />
          </div>
          <label className="flex items-start gap-2 text-sm text-white">
            <input
              type="checkbox" id="opp_escrow" className="mt-1"
              checked={form.escrow_required}
              onChange={(e) => setForm({ ...form, escrow_required: e.target.checked })}
            />
            <span>
              The Upfront Payment goes through escrow
              <span className="block text-xs text-grape-soft">
                Required when the latest delivery target is after the 30th Business Day from the Order Effective Date (MSA 6.2).
                Turn off for a direct wire; the Payment substages are then skipped.
              </span>
            </span>
          </label>

          <div>
            <label className="label" htmlFor="opp_node_spec">Node specification override (Order Form)</label>
            <textarea id="opp_node_spec" className="input" rows={2} maxLength={500}
              placeholder="Leave blank: filled automatically from the TensorBay GPU spec sheet"
              value={form.node_spec} onChange={(e) => setForm({ ...form, node_spec: e.target.value })} />
            <p className="mt-1 text-xs text-grape-soft">Only type here to replace the spec sheet line in every document of this deal.</p>
          </div>

          <span className="eyebrow mt-2">DELIVERY &amp; PAYMENT (ORDER FORM)</span>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label className="label" htmlFor="opp_first_delivery">First delivery target</label>
              <DateInput id="opp_first_delivery" className="input"
                value={form.first_delivery_date ?? ''}
                onChange={(e) => setForm({ ...form, first_delivery_date: e.target.value || null })} />
            </div>
            <div>
              <label className="label" htmlFor="opp_latest_delivery">Latest delivery target (all capacity)</label>
              <DateInput id="opp_latest_delivery" className="input"
                value={form.latest_delivery_date ?? ''}
                onChange={(e) => setForm({ ...form, latest_delivery_date: e.target.value || null })} />
            </div>
            <div>
              <label className="label" htmlFor="opp_upfront">Upfront Payment (% of Committed Value)</label>
              <input id="opp_upfront" type="number" min={0.01} max={99.99} step="0.01" className="input"
                placeholder="e.g. 30"
                value={form.upfront_pct}
                onChange={(e) => setForm({ ...form, upfront_pct: e.target.value })} />
              <p className="mt-1 text-xs text-grape-soft">Greater than 0% and less than 100%. No default.</p>
            </div>
            <div>
              <label className="label" htmlFor="opp_pay_structure">Payment structure (balance)</label>
              <select id="opp_pay_structure" className="input" value={form.payment_structure}
                onChange={(e) => setForm({ ...form, payment_structure: e.target.value })}>
                <option value="">Not decided</option>
                <option value="A">A. Monthly installments</option>
                <option value="B">B. Quarterly installments + deposit</option>
                <option value="C">C. Monthly installments + Security</option>
                <option value="D">D. Other balance schedule</option>
              </select>
            </div>
          </div>

            </div>
          </div>

          {(createMut.isError || updateMut.isError) && (
            <ErrorState error={createMut.error ?? updateMut.error} />
          )}

          <div className="flex flex-col gap-3 border-t border-white/10 pt-4">
            <span className="eyebrow">PEOPLE &amp; PAYMENT</span>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div>
                <label className="label" htmlFor="opp_ae">AE (Account Executive)</label>
                <select id="opp_ae" className="input" value={form.ae_id} onChange={(e) => setForm({ ...form, ae_id: e.target.value })}>
                  <option value="">—</option>{ofType('AE').map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
                </select>
              </div>
              <div>
                <label className="label" htmlFor="opp_am">AM (Account Manager)</label>
                <select id="opp_am" className="input" value={form.am_id} onChange={(e) => setForm({ ...form, am_id: e.target.value })}>
                  <option value="">—</option>{ofType('AM').map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
                </select>
              </div>
              <div>
                <label className="label" htmlFor="opp_ref">Referral</label>
                <select id="opp_ref" className="input" value={form.referral_id} onChange={(e) => { if (e.target.value === '__new') setNewRef(''); else setForm({ ...form, referral_id: e.target.value }); }}>
                  <option value="">No referral</option>
                  {ofType('FINDER').map((x) => <option key={x.id} value={x.id}>{x.name}</option>)}
                  <option value="__new">+ New referral…</option>
                </select>
              </div>
            </div>
            {newRef !== null && (
              <div className="flex items-end gap-2" data-testid="new-referral">
                <div className="flex-1"><label className="label" htmlFor="opp_ref_name">New referral name</label>
                  <input id="opp_ref_name" className="input" value={newRef} onChange={(e) => setNewRef(e.target.value)} /></div>
                <button type="button" className="btn-primary" disabled={!newRef.trim() || refMut.isPending} onClick={() => refMut.mutate(newRef.trim())}>Register</button>
                <button type="button" className="btn-ghost" onClick={() => setNewRef(null)}>Cancel</button>
              </div>
            )}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div>
                <label className="label" htmlFor="opp_paid">Payment</label>
                <select id="opp_paid" className="input" value={form.payment_status} data-testid="opp-payment"
                  onChange={(e) => setForm({ ...form, payment_status: e.target.value as OpportunityInput['payment_status'] })}>
                  <option value="UNPAID">Unpaid</option><option value="PARTIAL">Partially paid</option><option value="PAID">Paid</option>
                </select>
              </div>
              {form.payment_status !== 'UNPAID' && (
                <>
                  <div>
                    <label className="label" htmlFor="opp_paid_amt">Amount paid (USD){form.payment_status === 'PAID' ? ' · blank = full value' : ''}</label>
                    <input id="opp_paid_amt" type="number" min={0} step="0.01" className="input" required={form.payment_status === 'PARTIAL'}
                      value={form.paid_amount} onChange={(e) => setForm({ ...form, paid_amount: e.target.value })} />
                  </div>
                  <div>
                    <label className="label" htmlFor="opp_paid_date">Paid on</label>
                    <DateInput id="opp_paid_date" className="input" value={form.paid_date ?? ''} onChange={(e) => setForm({ ...form, paid_date: e.target.value || null })} />
                  </div>
                </>
              )}
            </div>
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
              <div>
                <label className="label" htmlFor="opp_msa_date">MSA date</label>
                <DateInput id="opp_msa_date" className="input" value={form.msa_date ?? ''} onChange={(e) => setForm({ ...form, msa_date: e.target.value || null })} />
                <span className="text-xs text-grape-soft">Set when the deal is signed. Fills the contract dates (effective date, cutoff, receipt deadline).</span>
              </div>
            </div>
            <p className="text-xs text-grape-soft">Payment is tracked apart from the stage: a deal can be paid before the deployment is done.</p>
          </div>

          {/* Stays in view while the form scrolls */}
          <div className="sticky bottom-0 -mb-1 flex justify-end gap-3 border-t border-white/10 bg-space-700 py-3">
            <button type="button" className="btn-ghost" onClick={onClose}>Cancel</button>
            {editing?.price_status === 'PENDING' && canApprove && (
              <button type="button" className="btn-ghost mr-auto text-amber-300" disabled={approvePriceMut.isPending}
                onClick={() => approvePriceMut.mutate()} data-testid="approve-price">Approve price below the minimum</button>
            )}
            {editing?.price_status === 'PENDING' && !canApprove && (
              <span className="mr-auto self-center text-xs text-amber-300">Price waiting for an administrator's approval</span>
            )}
            {editing?.min_order_status === 'PENDING' && canApprove && (
              <button type="button" className="btn-ghost mr-auto text-amber-300" disabled={approveMut.isPending}
                onClick={() => approveMut.mutate()} data-testid="approve-minimum">Approve order below the minimum</button>
            )}
            {editing?.min_order_status === 'PENDING' && !canApprove && (
              <span className="mr-auto self-center text-xs text-amber-300">Waiting for an administrator's approval</span>
            )}
            <button type="submit" className="btn-primary" disabled={createMut.isPending || updateMut.isPending || form.quantity % GPUS_PER_SERVER !== 0}>
              {createMut.isPending || updateMut.isPending
                ? 'Saving…'
                : editing ? 'Save Changes' : 'Create Opportunity'}
            </button>
          </div>
        </form>
      </Modal>

  );
}

// --------------------------------------------------------------------------- //
// --------------------------------------------------------------------------- //
// Capacity Check panel — the gate before quoting (plan §9)
// --------------------------------------------------------------------------- //
function CapacityCheckPanel({ gpuModel, quantity }: { gpuModel: string; quantity: number }) {
  const [checkKey, setCheckKey] = useState<string | null>(null);

  const q = useQuery({
    queryKey: ['capacity-check', checkKey],
    queryFn: () =>
      api.get<CapacityCheck>(
        `/v1/capacity/check?gpu_model=${encodeURIComponent(gpuModel)}&quantity=${quantity}`,
      ),
    enabled: checkKey !== null,
  });

  return (
    <div className="card flex flex-col gap-3">
      <div className="flex items-center justify-between gap-3">
        <div>
          <span className="eyebrow">Capacity Check</span>
          <p className="text-xs text-grape-soft">Verify availability before quoting.</p>
        </div>
        <button
          type="button"
          className="btn-ghost text-sm"
          disabled={!gpuModel || quantity < 1}
          onClick={() => setCheckKey(`${gpuModel}:${quantity}:${Date.now()}`)}
        >
          Check {num(quantity)} × {gpuModel || '—'}
        </button>
      </div>

      {q.isFetching ? (
        <Spinner label="Checking capacity…" />
      ) : q.isError ? (
        <ErrorState error={q.error} />
      ) : q.data ? (
        <div className="flex flex-wrap items-center gap-4 text-sm">
          <Badge tone={AVAIL_TONE[q.data.status]}>{q.data.status.replace('_', ' ')}</Badge>
          <span className="text-grape-soft">Requested <b className="text-white">{num(q.data.requested)}</b></span>
          <span className="text-grape-soft">In stock <b className="text-white">{num(q.data.available)}</b></span>
          <span className="text-grape-soft">Listed now <b className="text-white">{num(q.data.listed_now)}</b></span>
          <span className="text-grape-soft">Coming <b className="text-white">{num(q.data.incoming + q.data.listed_later)}</b></span>
          {q.data.gap > 0 && <span className="text-flamingo">Short today <b>{num(q.data.gap)}</b></span>}
          {q.data.listed.length > 0 ? (
            <ul className="w-full text-xs text-grape-soft" data-testid="capacity-listed">
              {q.data.listed.map((x, i) => (
                <li key={i}>
                  <span className="text-white">{x.gpu_model}{x.cooling ? ` · ${x.cooling === 'AIR' ? 'Air' : 'Liquid'}` : ''}</span>
                  {' '}{x.racks != null ? `${num(x.racks)} racks (${num(x.gpus)} GPUs)` : `${num(x.gpus)} GPUs`} · {x.site}{x.supplier ? ` (${x.supplier})` : ''} · {listedWhen(x.available_from)}
                </li>
              ))}
            </ul>
          ) : (
            <p className="w-full text-xs text-grape-soft">Nothing for this platform on the Capacity availability list.</p>
          )}
        </div>
      ) : null}
    </div>
  );
}

// --------------------------------------------------------------------------- //
// OwnerAutocomplete — free-text account-owner field with a real-time directory
// dropdown. Typing keeps the free text as the name (and clears email/sub, since
// it's no longer a verified directory match); picking a suggestion stores the
// full {name, email, sub}. Backed by GET /v1/directory/users?q=.
// --------------------------------------------------------------------------- //
interface DirectoryUser {
  sub: string;
  email: string | null;
  name: string | null;
}

function OwnerAutocomplete({
  value,
  email,
  onChange,
}: {
  value: string;
  email: string | null;
  onChange: (name: string, email: string | null, sub: string | null) => void;
}) {
  const [open, setOpen] = useState(false);
  const [debounced, setDebounced] = useState(value);
  const boxRef = useRef<HTMLDivElement>(null);

  // Debounce the typed value before querying the directory.
  useEffect(() => {
    const t = setTimeout(() => setDebounced(value.trim()), 200);
    return () => clearTimeout(t);
  }, [value]);

  // Close the dropdown on outside click.
  useEffect(() => {
    function onDoc(e: MouseEvent) {
      if (boxRef.current && !boxRef.current.contains(e.target as Node)) setOpen(false);
    }
    document.addEventListener('mousedown', onDoc);
    return () => document.removeEventListener('mousedown', onDoc);
  }, []);

  const q = useQuery({
    queryKey: ['directory', 'users', debounced],
    queryFn: () =>
      api.get<DirectoryUser[]>(
        `/v1/directory/users${debounced ? `?q=${encodeURIComponent(debounced)}` : ''}`,
      ),
    enabled: open,
    staleTime: 60_000,
  });

  const results = q.data ?? [];

  return (
    <div ref={boxRef} className="relative">
      <input
        id="opp_owner"
        className="input"
        placeholder="Type a name — suggestions from your directory"
        autoComplete="off"
        value={value}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          // Free text: keep the typed name, drop the verified email/sub.
          onChange(e.target.value, null, null);
          setOpen(true);
        }}
      />
      {/* Show the verified email when the current value came from a directory pick. */}
      {email && (
        <p className="mt-1 text-xs text-cyan">✓ {email}</p>
      )}
      {open && (
        <div className="absolute z-20 mt-1 max-h-56 w-full overflow-auto rounded-xl border border-white/10 bg-space-700 shadow-card">
          {q.isLoading ? (
            <div className="px-3 py-2 text-xs text-grape-soft">Searching…</div>
          ) : results.length === 0 ? (
            <div className="px-3 py-2 text-xs text-grape-soft">
              No directory match — free text will be saved as-is.
            </div>
          ) : (
            results.map((u) => {
              const display = u.name ?? u.email ?? u.sub;
              return (
                <button
                  key={u.sub}
                  type="button"
                  className="flex w-full flex-col items-start gap-0.5 px-3 py-2 text-left transition hover:bg-white/5"
                  onClick={() => {
                    onChange(display, u.email, u.sub);
                    setOpen(false);
                  }}
                >
                  <span className="text-sm text-white">{display}</span>
                  {u.email && u.email !== display && (
                    <span className="text-xs text-grape-soft">{u.email}</span>
                  )}
                </button>
              );
            })
          )}
        </div>
      )}
    </div>
  );
}
