// DocuSign account for sending documents for signature (Super Admin).
// An integration key with JWT access, the user it acts as, the account, and who signs for TensorBay.
import { useState, type FormEvent } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { api } from '../api';
import { hasPermission } from '../permissions';
import { useToast, errMessage } from '../components/toast';
import { Badge, Spinner, ErrorState } from '../components/ui';

interface Connection {
  configured: boolean; environment: string | null; integration_key: string | null; user_id: string | null; account_id: string | null;
  has_key: boolean; signer_name: string | null; signer_email: string | null; connected_at: string | null; last_error: string | null;
  needs_consent: boolean; consent_url: string | null;
}

export default function EsignSettings() {
  const isAdmin = hasPermission('user.admin');
  const qc = useQueryClient();
  const toast = useToast();
  const q = useQuery({ queryKey: ['esign', 'connection'], queryFn: () => api.get<Connection>('/v1/esign/connection'), enabled: isAdmin });
  const refresh = () => qc.invalidateQueries({ queryKey: ['esign'] });
  const [f, setF] = useState<Record<string, string> | null>(null);
  const c = q.data;
  const form = f ?? {
    environment: c?.environment ?? 'demo', integration_key: c?.integration_key ?? '', user_id: c?.user_id ?? '', account_id: c?.account_id ?? '',
    private_key: '', signer_name: c?.signer_name ?? 'Mauricio Cesar de Carvalho', signer_email: c?.signer_email ?? 'mcarvalho@tensorbay.io',
  };
  const set = (k: string) => (e: { target: { value: string } }) => setF({ ...form, [k]: e.target.value });

  const test = useMutation({
    mutationFn: () => api.post<Connection>('/v1/esign/connection/test', {}),
    onSuccess: (r) => { r.connected_at ? toast.success('Connected to DocuSign') : toast.error(r.last_error ?? 'Could not connect'); refresh(); },
    onError: (e) => toast.error(errMessage(e, 'Could not test DocuSign')),
  });
  const save = useMutation({
    mutationFn: () => api.put<Connection>('/v1/esign/connection', { ...form, private_key: form.private_key.trim() || null }),
    onSuccess: () => { setF(null); toast.success('Saved. Testing the connection…'); refresh(); test.mutate(); },
    onError: (e) => toast.error(errMessage(e, 'Could not save')),
  });
  const remove = useMutation({
    mutationFn: () => api.del('/v1/esign/connection'),
    onSuccess: () => { toast.success('DocuSign removed'); setF(null); refresh(); },
    onError: (e) => toast.error(errMessage(e, 'Could not remove')),
  });

  if (!isAdmin) return null;
  if (q.isLoading) return <Spinner label="Loading DocuSign…" />;
  if (q.isError) return <ErrorState error={q.error} />;

  return (
    <section className="card flex flex-col gap-4" data-testid="esign-settings">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <span className="eyebrow">E-SIGNATURE</span>
          <h2 className="text-lg">DocuSign</h2>
        </div>
        {c?.configured && (c.connected_at ? <Badge tone="success">connected</Badge> : <Badge tone="warning">not connected</Badge>)}
      </div>
      <p className="text-sm text-grape-soft">
        Documents are sent for signature from the deal (and from Referrals). Each document goes in its own envelope, TensorBay and the other
        party sign in any order, and initials are asked on every page. Signed copies are filed in Drive next to the document.
      </p>
      {c?.last_error && <p className="rounded-xl bg-flamingo/10 p-3 text-sm text-flamingo" data-testid="esign-error">{c.last_error}</p>}
      {c?.needs_consent && c.consent_url && (
        <p className="text-sm">
          <a className="text-cyan underline" href={c.consent_url} target="_blank" rel="noreferrer">Grant DocuSign consent</a>
          <span className="text-grape-soft"> (once per user; the redirect URL below must be registered on the integration key), then test again.</span>
        </p>
      )}
      <form className="grid grid-cols-1 gap-4 sm:grid-cols-2" onSubmit={(e: FormEvent) => { e.preventDefault(); save.mutate(); }}>
        <div>
          <label className="label" htmlFor="es_env">Environment</label>
          <select id="es_env" className="input" value={form.environment} onChange={set('environment')}>
            <option value="demo">Sandbox (demo)</option>
            <option value="production">Production</option>
          </select>
        </div>
        <div>
          <label className="label" htmlFor="es_key">Integration key</label>
          <input id="es_key" className="input" required value={form.integration_key} onChange={set('integration_key')} />
        </div>
        <div>
          <label className="label" htmlFor="es_user">API user ID (GUID)</label>
          <input id="es_user" className="input" required value={form.user_id} onChange={set('user_id')} />
        </div>
        <div>
          <label className="label" htmlFor="es_acc">Account ID</label>
          <input id="es_acc" className="input" required value={form.account_id} onChange={set('account_id')} />
        </div>
        <div className="sm:col-span-2">
          <label className="label" htmlFor="es_pk">RSA private key {c?.has_key && <span className="text-grape-soft">(saved; leave empty to keep it)</span>}</label>
          <textarea id="es_pk" className="input font-mono text-xs" rows={4} placeholder="-----BEGIN RSA PRIVATE KEY-----" required={!c?.has_key}
            value={form.private_key} onChange={set('private_key')} autoComplete="off" />
        </div>
        <div>
          <label className="label" htmlFor="es_sn">Signs for TensorBay: name</label>
          <input id="es_sn" className="input" required value={form.signer_name} onChange={set('signer_name')} />
        </div>
        <div>
          <label className="label" htmlFor="es_se">Signs for TensorBay: email</label>
          <input id="es_se" className="input" type="email" required value={form.signer_email} onChange={set('signer_email')} />
        </div>
        <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
          <button type="submit" className="btn-primary" data-testid="esign-save" disabled={save.isPending}>{save.isPending ? 'Saving…' : 'Save and test'}</button>
          {c?.configured && <button type="button" className="btn-ghost" disabled={test.isPending} onClick={() => test.mutate()}>Test connection</button>}
          {c?.configured && <button type="button" className="btn-ghost text-flamingo"
            onClick={() => { if (confirm('Remove the DocuSign connection? Envelopes already sent keep working in DocuSign.')) remove.mutate(); }}>Remove</button>}
        </div>
      </form>
      <p className="text-xs text-grape-soft">
        In DocuSign (Settings, Apps and Keys): create an integration key with “Authorization Code Grant” and an RSA keypair, and add{' '}
        <code className="select-all text-cyan">https://developers.docusign.com/platform/auth/consent</code> as a redirect URI. The private
        key is stored encrypted and never shown again. No webhook setup is needed: every envelope carries its own private callback link.
      </p>
    </section>
  );
}
