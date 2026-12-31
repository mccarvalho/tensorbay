// Referral partners (finders): the register that feeds the deals and the Commercial Partnership and Referral Agreement.
// The commission is always a flat 3% (see the standard form), so there is nothing to choose per partner.
import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { hasPermission } from '../permissions';
import { useToast, errMessage } from '../components/toast';
import SignatureActions from '../components/SignatureActions';
import { Badge, DataTable, EmptyState, ErrorState, Modal, SectionHeader, Spinner, type Column } from '../components/ui';

interface Referral {
  id: string; name: string; status: string; email: string | null; notes: string | null;
  legal_name: string | null; company_form: string | null; jurisdiction: string | null; registration_number: string | null;
  registered_address: string | null; signatory_name: string | null; signatory_title: string | null; signatory_email: string | null;
  referral_code: string | null; referral_aliases: string | null;
}

const EMPTY = { name: '', email: '', legal_name: '', company_form: '', jurisdiction: '', registration_number: '', registered_address: '',
  signatory_name: '', signatory_title: '', signatory_email: '', referral_aliases: '', notes: '' };

export default function Referrals() {
  const qc = useQueryClient();
  const toast = useToast();
  const canWrite = hasPermission('customer.write');
  const canDoc = hasPermission('document.generate');
  const [editing, setEditing] = useState<Referral | 'new' | null>(null);
  const q = useQuery({ queryKey: ['referrals'], queryFn: () => api.get<Referral[]>('/v1/sales/referrals') });

  // One button: files the agreement in Drive (Referrals/<partner>/, replacing an earlier copy).
  const agreement = useMutation({
    mutationFn: (r: Referral) => api.post<{ file_name: string; drive_url: string | null }>(`/v1/sales/referrals/${r.id}/agreement/drive`, {}),
    onSuccess: (r) => toast.success(`Agreement saved in Google Drive (${r.file_name})`),
    onError: (e) => toast.error(errMessage(e, 'Could not save the agreement to Drive')),
  });

  const cols: Array<Column<Referral>> = [
    { key: 'name', header: 'Referral', render: (r) => <div className="flex flex-col"><span className="font-medium text-white">{r.name}</span>
      {r.legal_name && r.legal_name !== r.name && <span className="text-xs text-grape-soft">{r.legal_name}</span>}</div> },
    { key: 'contact', header: 'Contact', render: (r) => <span className="text-xs text-grape-soft">{r.email ?? '—'}</span> },
    { key: 'signatory', header: 'Signatory', render: (r) => r.signatory_name ? <span className="text-xs">{r.signatory_name}{r.signatory_title ? `, ${r.signatory_title}` : ''}</span> : <span className="text-xs text-grape-soft">to complete</span> },
    { key: 'form', header: 'Form link', render: (r) => r.referral_code ? (
      <button type="button" className="btn-ghost px-2.5 py-1 text-xs" data-testid={`copy-link-${r.id}`} title={`${r.referral_code}: partners use this link to send indications`}
        onClick={() => { void navigator.clipboard.writeText(`${window.location.origin}/refer/${r.referral_code}`); toast.success('Form link copied'); }}>Copy link</button>
    ) : <span className="text-xs text-grape-soft">—</span> },
    { key: 'status', header: '', render: (r) => <Badge tone={r.status === 'ACTIVE' ? 'success' : 'neutral'}>{r.status}</Badge> },
    { key: 'a', header: '', className: 'text-right', render: (r) => (
      <span className="flex justify-end gap-2">
        {canDoc && <button type="button" className="btn-ghost px-2.5 py-1 text-xs" data-testid={`agreement-${r.id}`} disabled={agreement.isPending} onClick={() => agreement.mutate(r)}>{agreement.isPending ? 'Saving…' : 'Agreement → Drive'}</button>}
        {canDoc && <SignatureActions source={{ type: 'referral', id: r.id }} compact />}
        {canWrite && <button type="button" className="btn-ghost px-2.5 py-1 text-xs" data-testid={`edit-${r.id}`} onClick={() => setEditing(r)}>Edit</button>}
      </span>) },
  ];

  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <SectionHeader eyebrow="COMMERCIAL · REFERRALS" title="Referral partners"
          description="Partners who bring deals. Each registered buyer earns the partner 3% (Introduction) or 5% (Full Support) of the net amounts collected, for up to 24 months, under the TensorBay Referral Agreement." />
        {canWrite && <button type="button" className="btn-primary" data-testid="new-referral-btn" onClick={() => setEditing('new')}>+ New referral</button>}
      </div>
      {q.isLoading ? <Spinner /> : q.isError ? <ErrorState error={q.error} /> : (
        <DataTable columns={cols} rows={q.data ?? []} rowKey={(r) => r.id}
          empty={<EmptyState title="No referral partners yet" hint="Register a partner here or from the opportunity form." />} />
      )}
      {editing && <ReferralModal referral={editing === 'new' ? null : editing} onClose={() => setEditing(null)}
        onSaved={() => { setEditing(null); qc.invalidateQueries({ queryKey: ['referrals'] }); qc.invalidateQueries({ queryKey: ['sales-people'] }); }} />}
    </div>
  );
}

interface PartnerContact { id: string; name: string | null; email: string; confirmed: boolean }

function PartnerContacts({ partnerId }: { partnerId: string }) {
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ['referral-contacts', partnerId], queryFn: () => api.get<PartnerContact[]>(`/v1/sales/referrals/${partnerId}/contacts`) });
  const refresh = () => qc.invalidateQueries({ queryKey: ['referral-contacts', partnerId] });
  const confirm = useMutation({
    mutationFn: (id: string) => api.patch(`/v1/sales/referrals/${partnerId}/contacts/${id}`, { confirmed: true }),
    onSuccess: refresh, onError: (e) => toast.error(errMessage(e, 'Could not confirm the contact')),
  });
  const remove = useMutation({
    mutationFn: (id: string) => api.del(`/v1/sales/referrals/${partnerId}/contacts/${id}`),
    onSuccess: refresh, onError: (e) => toast.error(errMessage(e, 'Could not remove the contact')),
  });
  const rows = q.data ?? [];
  return (
    <div className="sm:col-span-2" data-testid="partner-contacts">
      <span className="eyebrow">PEOPLE WHO SEND INDICATIONS</span>
      {rows.length === 0 ? <p className="mt-1 text-xs text-grape-soft">Nobody yet. People are added when they send an email or fill the form.</p> : (
        <ul className="mt-2 flex flex-col gap-1">
          {rows.map((c) => (
            <li key={c.id} className="flex items-center justify-between gap-2 text-sm">
              <span><span className="text-white">{c.name || c.email}</span>{c.name ? <span className="text-xs text-grape-soft"> · {c.email}</span> : null}
                {!c.confirmed && <span className="ml-2"><Badge tone="warning">to confirm</Badge></span>}</span>
              <span className="flex gap-2">
                {!c.confirmed && <button type="button" className="btn-ghost px-2 py-0.5 text-xs" onClick={() => confirm.mutate(c.id)}>Confirm</button>}
                <button type="button" className="btn-ghost px-2 py-0.5 text-xs text-flamingo" onClick={() => remove.mutate(c.id)}>Remove</button>
              </span>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function ReferralModal({ referral, onClose, onSaved }: { referral: Referral | null; onClose: () => void; onSaved: () => void }) {
  const toast = useToast();
  const [f, setF] = useState(referral ? Object.fromEntries(Object.keys(EMPTY).map((k) => [k, (referral as unknown as Record<string, string | null>)[k] ?? ''])) as typeof EMPTY : EMPTY);
  const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value });
  const save = useMutation({
    mutationFn: () => {
      const body = Object.fromEntries(Object.entries(f).map(([k, v]) => [k, k === 'name' ? v.trim() : (v.trim() || null)]));
      return referral ? api.patch(`/v1/sales/referrals/${referral.id}`, body) : api.post('/v1/sales/referrals', body);
    },
    onSuccess: () => { toast.success('Referral saved'); onSaved(); },
    onError: (e) => toast.error(errMessage(e, 'Could not save the referral')),
  });
  const field = (k: keyof typeof EMPTY, label: string, span = false, ph = '') => (
    <div className={span ? 'sm:col-span-2' : ''}><label className="label" htmlFor={`rf_${k}`}>{label}</label>
      <input id={`rf_${k}`} className="input" value={f[k]} placeholder={ph} onChange={set(k)} /></div>);
  return (
    <Modal open onClose={onClose} size="wide" title={referral ? `Edit ${referral.name}` : 'New referral'}>
      <form className="flex flex-col gap-4" onSubmit={(e: FormEvent) => { e.preventDefault(); save.mutate(); }}>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div><label className="label" htmlFor="rf_name">Name *</label><input id="rf_name" className="input" required value={f.name} onChange={set('name')} /></div>
          {field('email', 'Email')}
          <div className="sm:col-span-2"><span className="eyebrow">FOR THE AGREEMENT</span></div>
          {field('legal_name', 'Legal name')}{field('company_form', 'Company form', false, 'limited liability company')}
          {field('jurisdiction', 'Jurisdiction', false, 'Delaware, USA')}{field('registration_number', 'Registration number')}
          {field('registered_address', 'Registered address', true)}
          {field('signatory_name', 'Signatory name')}{field('signatory_title', 'Signatory title')}
          {field('signatory_email', 'Signatory email', true)}
          <div className="sm:col-span-2"><span className="eyebrow">INDICATIONS BY EMAIL OR FORM</span></div>
          {referral?.referral_code && <div className="sm:col-span-2 text-xs text-grape-soft">Partner code: <code className="select-all text-cyan">{referral.referral_code}</code>. It identifies this partner when it is in the subject of an email, and in the private form link.</div>}
          {field('referral_aliases', 'Other sender addresses or domains', true, 'ana@gmail.com @partner-group.com')}
          {referral && <PartnerContacts partnerId={referral.id} />}
          <div className="sm:col-span-2"><label className="label" htmlFor="rf_notes">Notes</label><textarea id="rf_notes" className="input" rows={2} value={f.notes} onChange={set('notes')} /></div>
        </div>
        <div className="flex justify-end gap-3">
          <button type="button" className="btn-ghost" onClick={onClose}>Cancel</button>
          <button type="submit" className="btn-primary" data-testid="referral-save" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save'}</button>
        </div>
      </form>
    </Modal>
  );
}
