// Types and labels of the Supply Chain deployments (GPUs we buy, from the data center contract to the first token).
import type { BadgeTone } from './components/ui';

export interface Window { clock_start: string; earliest: string; latest: string }
export interface DeploymentSummary {
  id: string; code: string; name: string; type: 'OWN_HARDWARE' | 'CLOUD_PROVIDER'; phase: string; health: string;
  gpu_model: string; cooling: string | null; units: number; quantity_unit: 'GPUS' | 'RACKS'; gpus_total: number;
  country: string | null; site_label: string; owner: string | null;
  target_rfs_date: string | null; commercial_release_date: string | null; rfs_forecast: string | null;
  progress_pct: number; open_blocked: number; next_milestone: string | null; next_milestone_date: string | null;
  window: Window | null; power_required_kw: string | null; power_contracted_kw: string | null; power_energized_kw: string | null;
  datacenter_id: string | null; notes: string | null; created_at: string;
}
export interface Party {
  id: string; supplier_id: string | null; name: string; role: string; legal_entity: string | null;
  contract_ref: string | null; scope: string | null; contact: string | null;
}
export interface Milestone {
  id: string; code: string; workstream: string; seq: number; name: string; owner: string | null; status: string;
  planned_date: string | null; forecast_date: string | null; actual_date: string | null; blocked_reason: string | null;
  clause: string | null; note: string | null; doc_url: string | null; is_gate: boolean;
}
export interface Cost {
  id: string; category: string; description: string; supplier_name: string | null; currency: string;
  amount_planned: string | null; amount_paid: string | null; due_date: string | null; paid_date: string | null;
  status: string; milestone_code: string | null; invoice_ref: string | null; fx_note: string | null; notes: string | null;
}
export interface UpdateNote { id: string; author: string | null; body: string; created_at: string }
export interface OrderLink {
  id: string; reference: string; status: string; servers: number; gpus_total: number; next_delivery: string | null;
  total_value: string | null; currency: string | null;
}
export interface DeploymentDetail extends DeploymentSummary {
  parties: Party[]; milestones: Milestone[]; workstreams: Array<[string, string]>; updates: UpdateNote[];
  orders: OrderLink[]; managed_availability: boolean; costs: Cost[] | null;
  cost_totals: Array<{ currency: string; planned: string; paid: string }> | null;
}

export const HEALTH_LABEL: Record<string, string> = {
  ON_TRACK: 'On track', AT_RISK: 'At risk', DELAYED: 'Delayed', READY: 'Ready for service', CANCELLED: 'Cancelled',
};
export const HEALTH_TONE: Record<string, BadgeTone> = {
  ON_TRACK: 'success', AT_RISK: 'warning', DELAYED: 'flamingo', READY: 'cyan', CANCELLED: 'neutral',
};
export const PHASE_LABEL: Record<string, string> = {
  PLANNING: 'Planning', PROCUREMENT: 'Purchase', MANUFACTURING: 'Manufacturing', LOGISTICS: 'Logistics',
  INSTALLATION: 'Installation', READY: 'Ready for service', CANCELLED: 'Cancelled',
};
export const MILESTONE_STATUS: Array<[string, string]> = [
  ['NOT_STARTED', 'Not started'], ['IN_PROGRESS', 'In progress'], ['DONE', 'Done'], ['BLOCKED', 'Blocked'], ['NOT_APPLICABLE', 'Not applicable'],
];
export const STATUS_TONE: Record<string, BadgeTone> = {
  NOT_STARTED: 'neutral', IN_PROGRESS: 'cyan', DONE: 'success', BLOCKED: 'flamingo', NOT_APPLICABLE: 'neutral',
};
export const PARTY_ROLES: Array<[string, string]> = [
  ['MANUFACTURER', 'Manufacturer'], ['SELLER_ASSEMBLER', 'Seller and assembler'], ['INSTALLER', 'Installation and go-live'],
  ['DATACENTER', 'Data center'], ['POWER', 'Power'], ['LOGISTICS', 'Logistics'], ['INSURER', 'Insurer'],
  ['SOFTWARE', 'Software'], ['CLOUD_PROVIDER', 'Cloud provider'], ['OTHER', 'Other'],
];
export const COST_CATEGORIES: Array<[string, string]> = [
  ['SERVER_PURCHASE', 'Server purchase'], ['DC_SETUP', 'Data center setup'], ['DC_MONTHLY', 'Data center monthly fee'],
  ['POWER', 'Power'], ['FREIGHT', 'Freight'], ['INSURANCE', 'Insurance'], ['SOFTWARE_LICENSES', 'Software licenses'],
  ['WARRANTY', 'Warranty'], ['INSTALLATION', 'Installation'], ['TAXES_CUSTOMS', 'Taxes and customs'], ['OTHER', 'Other'],
];
export const label = (pairs: Array<[string, string]>, key: string): string => pairs.find(([k]) => k === key)?.[1] ?? key;

export const qtyText = (d: Pick<DeploymentSummary, 'units' | 'quantity_unit' | 'gpus_total'>): string =>
  d.quantity_unit === 'RACKS'
    ? `${d.units.toLocaleString('en-US')} racks · ${d.gpus_total.toLocaleString('en-US')} GPUs`
    : `${d.units.toLocaleString('en-US')} servers · ${d.gpus_total.toLocaleString('en-US')} GPUs`;

export const money = (v: string | number | null, currency: string): string =>
  v == null || v === '' ? '—' : Number(v).toLocaleString('en-US', { style: 'currency', currency, maximumFractionDigits: 2 });
