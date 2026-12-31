// Send a document for signature (DocuSign) and follow its envelopes. Used on deal documents and on referral partners.
import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { hasPermission } from '../permissions';
import { useToast, errMessage } from './toast';
import { Badge, Modal, type BadgeTone } from './ui';
import { fmtDateTime } from '../dates';

interface Envelope {
  id: string; source_type: string; source_id: string; title: string; status: 'SENT' | 'DELIVERED' | 'COMPLETED' | 'DECLINED' | 'VOIDED' | 'FAILED';
  signers: Array<{ role: string; name: string; email: string; status: string; signed_at: string | null }> | null;
  sent_at: string | null; completed_at: string | null; declined_reason: string | null; has_signed_copy: boolean;
  drive_url: string | null; drive_error: string | null; error: string | null; created_at: string;
}
interface Plan { roles: string[]; suggestions: Record<string, { name: string; email: string }>; appended_signature_page: boolean; placeholders: string[]; stale_signatory: boolean }
interface EsignStatus { ready: boolean; configured: boolean }

const ROLE_LABEL: Record<string, string> = { tensorbay: 'TensorBay', counterparty: 'Other party', escrow_agent: 'Escrow agent' };
const TONE: Record<Envelope['status'], BadgeTone> = { SENT: 'cyan', DELIVERED: 'grape', COMPLETED: 'success', DECLINED: 'flamingo', VOIDED: 'neutral', FAILED: 'flamingo' };
const LABEL: Record<Envelope['status'], string> = {
  SENT: 'Sent for signature', DELIVERED: 'Opened', COMPLETED: 'Signed by all', DECLINED: 'Declined', VOIDED: 'Voided', FAILED: 'Not sent',
};

type Source = { type: 'document'; id: string } | { type: 'referral'; id: string };
const base = (s: Source) => (s.type === 'document' ? `/v1/esign/documents/${s.id}` : `/v1/esign/referrals/${s.id}`);

async function downloadPdf(path: string, name: string) {
  const { blob, filename } = await api.download(path);
  const a = document.createElement('a');
  a.href = URL.createObjectURL(blob); a.download = filename || name; a.click();
}

export default function SignatureActions({ source, compact = false }: { source: Source; compact?: boolean }) {
  const qc = useQueryClient();
  const toast = useToast();
  const canSend = hasPermission('document.generate');
  const [open, setOpen] = useState(false);
  const key = ['esign', 'envelopes', source.type, source.id];
  const status = useQuery({ queryKey: ['esign', 'status'], queryFn: () => api.get<EsignStatus>('/v1/esign/status'), enabled: canSend, staleTime: 60_000 });
  const envs = useQuery({
    queryKey: key,
    queryFn: () => api.get<Envelope[]>(`/v1/esign/envelopes?source_type=${source.type}&source_id=${source.id}`),
    refetchInterval: (q) => ((q.state.data ?? []).some((e) => e.status === 'SENT' || e.status === 'DELIVERED') ? 15_000 : false),
  });
  const refresh = () => qc.invalidateQueries({ queryKey: key });
  const act = useMutation({
    mutationFn: (v: { id: string; action: 'refresh' | 'resend' | 'void' }) =>
      api.post<Envelope>(`/v1/esign/envelopes/${v.id}/${v.action}${v.action === 'void' ? '?reason=Withdrawn%20by%20TensorBay' : ''}`, {}),
    onSuccess: (_r, v) => { toast.success(v.action === 'resend' ? 'Reminder sent' : v.action === 'void' ? 'Envelope voided' : 'Updated'); refresh(); },
    onError: (e) => toast.error(errMessage(e, 'DocuSign did not accept that')),
  });

  const list = envs.data ?? [];
  const latest = list[0];
  const outForSignature = list.some((e) => e.status === 'SENT' || e.status === 'DELIVERED');

  return (
    <>
      {canSend && status.data?.ready && !outForSignature && (
        <button type="button" className="btn-ghost px-2 py-0.5 text-xs" data-testid={`sign-${source.id}`} onClick={() => setOpen(true)}>
          {latest && (latest.status === 'DECLINED' || latest.status === 'VOIDED') ? 'Send for signature again' : 'Send for signature'}
        </button>
      )}
      {canSend && status.data && !status.data.ready && !compact && (
        <span className="text-xs text-grape-soft" title="An administrator connects DocuSign in Admin">Signature: DocuSign not connected</span>
      )}
      {list.length > 0 && (
        <div className="basis-full" data-testid={`envelopes-${source.id}`}>
          {list.slice(0, outForSignature || latest?.status === 'COMPLETED' ? 1 : 2).map((e) => (
            <div key={e.id} className="mt-1 flex flex-col gap-1 rounded-xl border border-white/5 bg-white/5 p-2 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <Badge tone={TONE[e.status]}>{LABEL[e.status]}</Badge>
                <span className="text-grape-soft">{e.sent_at ? fmtDateTime(e.sent_at) : fmtDateTime(e.created_at)}</span>
                {(e.signers ?? []).map((s) => (
                  <span key={s.role} className={s.status === 'completed' ? 'text-success' : 'text-grape-soft'}>
                    {s.status === 'completed' ? '✓' : '○'} {s.name} ({ROLE_LABEL[s.role] ?? s.role})
                  </span>
                ))}
                <span className="ml-auto flex flex-wrap gap-1.5">
                  {(e.status === 'SENT' || e.status === 'DELIVERED') && canSend && (
                    <>
                      <button type="button" className="btn-ghost px-2 py-0.5" disabled={act.isPending} onClick={() => act.mutate({ id: e.id, action: 'refresh' })}>Refresh</button>
                      <button type="button" className="btn-ghost px-2 py-0.5" disabled={act.isPending} onClick={() => act.mutate({ id: e.id, action: 'resend' })}>Remind</button>
                      <button type="button" className="btn-ghost px-2 py-0.5 text-flamingo" disabled={act.isPending}
                        onClick={() => { if (confirm('Void this envelope? The signers can no longer sign it.')) act.mutate({ id: e.id, action: 'void' }); }}>Void</button>
                    </>
                  )}
                  {e.has_signed_copy && (
                    <>
                      <button type="button" className="btn-ghost px-2 py-0.5" onClick={() => downloadPdf(`/v1/esign/envelopes/${e.id}/signed`, 'signed.pdf')}>Signed PDF</button>
                      <button type="button" className="btn-ghost px-2 py-0.5" onClick={() => downloadPdf(`/v1/esign/envelopes/${e.id}/certificate`, 'certificate.pdf')}>Certificate</button>
                    </>
                  )}
                  {e.drive_url && <a className="btn-ghost px-2 py-0.5" href={e.drive_url} target="_blank" rel="noreferrer">Signed copy in Drive</a>}
                </span>
              </div>
              {e.declined_reason && (e.status === 'DECLINED' || e.status === 'VOIDED') && <span className="text-flamingo">{e.declined_reason}</span>}
              {e.error && <span className="text-flamingo">{e.error}</span>}
              {e.drive_error && e.status === 'COMPLETED' && <span className="text-flamingo">Drive: {e.drive_error}</span>}
            </div>
          ))}
        </div>
      )}
      {open && <SendModal source={source} onClose={() => setOpen(false)} onSent={() => { setOpen(false); refresh(); }} />}
    </>
  );
}

function SendModal({ source, onClose, onSent }: { source: Source; onClose: () => void; onSent: () => void }) {
  const toast = useToast();
  const plan = useQuery({ queryKey: ['esign', 'plan', source.type, source.id], queryFn: () => api.get<Plan>(`${base(source)}/plan`), gcTime: 0 });
  const [edits, setEdits] = useState<Record<string, { name: string; email: string }>>({});
  const roles = plan.data?.roles ?? [];
  const value = (role: string) => edits[role] ?? plan.data?.suggestions[role] ?? { name: '', email: '' };
  const set = (role: string, k: 'name' | 'email', v: string) => setEdits({ ...edits, [role]: { ...value(role), [k]: v } });
  const send = useMutation({
    mutationFn: () => api.post(`${base(source)}/send`, { signers: roles.map((r) => ({ role: r, name: value(r).name.trim(), email: value(r).email.trim() })) }),
    onSuccess: () => { toast.success('Sent for signature. DocuSign emails each signer.'); onSent(); },
    onError: (e) => toast.error(errMessage(e, 'Could not send for signature')),
  });
  return (
    <Modal open onClose={onClose} title="Send for signature">
      {plan.isLoading ? <p className="text-sm text-grape-soft">Reading the document…</p> : plan.isError ? (
        <p className="text-sm text-flamingo">{errMessage(plan.error, 'Could not read the document')}</p>
      ) : (
        <form className="flex flex-col gap-4" onSubmit={(e: FormEvent) => { e.preventDefault(); send.mutate(); }}>
          <p className="text-sm text-grape-soft">
            One envelope for this document. Everybody can sign in any order, and each signer initials every page.
            {plan.data?.appended_signature_page && ' This document has no signature block, so a signature page is added at the end of the copy sent.'}
          </p>
          {plan.data?.stale_signatory && (
            <p className="rounded-xl bg-flamingo/10 p-3 text-sm text-flamingo" data-testid="esign-stale">
              This document still names the previous TensorBay signatory. Generate it again before sending.
            </p>
          )}
          {(plan.data?.placeholders.length ?? 0) > 0 && (
            <p className="rounded-xl bg-warning/10 p-3 text-sm text-warning" data-testid="esign-blanks">
              Still blank or marked for review in the document: {plan.data!.placeholders.join(', ')}. Complete them (for example the customer or partner details) before sending, or send it as it is.
            </p>
          )}
          {roles.map((role) => (
            <div key={role} className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              <div className="sm:col-span-2"><span className="eyebrow">{(ROLE_LABEL[role] ?? role).toUpperCase()} SIGNS</span></div>
              <div>
                <label className="label" htmlFor={`sg_${role}_n`}>Name</label>
                <input id={`sg_${role}_n`} className="input" required value={value(role).name} onChange={(e) => set(role, 'name', e.target.value)} />
              </div>
              <div>
                <label className="label" htmlFor={`sg_${role}_e`}>Email</label>
                <input id={`sg_${role}_e`} className="input" type="email" required value={value(role).email} onChange={(e) => set(role, 'email', e.target.value)} />
              </div>
            </div>
          ))}
          <div className="flex justify-end gap-3">
            <button type="button" className="btn-ghost" onClick={onClose}>Cancel</button>
            <button type="submit" className="btn-primary" data-testid="esign-send" disabled={send.isPending}>{send.isPending ? 'Sending…' : (plan.data?.placeholders.length ?? 0) > 0 ? 'Send anyway' : 'Send'}</button>
          </div>
        </form>
      )}
    </Modal>
  );
}
