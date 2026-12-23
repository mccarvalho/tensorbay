// Public page (no login): a referral partner indicates a customer to TensorBay.
// The partner's private link carries its code (/refer/<code>). Without a code the person says who they are
// and TensorBay confirms the partner. English only: partners are international.
import { useEffect, useState, type FormEvent, type ReactNode } from 'react';
import { useParams } from 'react-router-dom';
import { config } from '../config';

const api = (path = '') => `${config.apiBaseUrl}/v1/public/referral${path}`;

async function readError(resp: Response): Promise<string> {
  try {
    const body = await resp.json();
    if (Array.isArray(body.detail)) return 'Please check the highlighted fields.';
    if (typeof body.detail === 'string') return body.detail;
  } catch { /* not JSON */ }
  return 'Something went wrong. Please try again.';
}

const EMPTY = {
  partner_name: '', partner_email: '',
  company: '', contact_name: '', contact_email: '', phone: '',
  gpu_model: '', gpu_count: '', region: '', country: '', notes: '', website: '',
};

function FieldBox({ id, label, required, hint, children }: { id: string; label: string; required?: boolean; hint?: string; children: ReactNode }) {
  return (
    <div>
      <label className="label" htmlFor={`rf_${id}`}>{label}{required && <span className="text-flamingo"> *</span>}</label>
      {children}
      {hint && <p className="mt-1 text-xs text-grape-soft">{hint}</p>}
    </div>
  );
}

export default function ReferralForm() {
  const { code = '' } = useParams();
  const [partner, setPartner] = useState<string | null>(null);
  const [fatal, setFatal] = useState<string | null>(null);
  const [ready, setReady] = useState(!code);
  const [v, setV] = useState(EMPTY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [reference, setReference] = useState<string | null>(null);

  useEffect(() => {
    document.title = 'TensorBay · Refer a customer';
    const meta = document.createElement('meta');
    meta.name = 'robots';
    meta.content = 'noindex,nofollow';
    document.head.appendChild(meta);
    return () => { document.head.removeChild(meta); };
  }, []);

  useEffect(() => {
    if (!code) return;
    fetch(api(`/${encodeURIComponent(code)}`), { cache: 'no-store' })
      .then(async (r) => {
        if (!r.ok) { setFatal(await readError(r)); return; }
        setPartner((await r.json()).partner_name);
        setReady(true);
      })
      .catch(() => setFatal('We could not load this page. Please check your connection and try again.'));
  }, [code]);

  const set = (k: keyof typeof EMPTY) => (e: { target: { value: string } }) => setV((cur) => ({ ...cur, [k]: e.target.value }));
  const orNull = (s: string) => (s.trim() ? s.trim() : null);

  async function submit(e: FormEvent) {
    e.preventDefault();
    setBusy(true); setError(null);
    const body = {
      code: code || null,
      partner_name: code ? null : orNull(v.partner_name), partner_email: code ? null : orNull(v.partner_email),
      company: v.company.trim(), contact_name: v.contact_name.trim(), contact_email: v.contact_email.trim(),
      phone: orNull(v.phone), gpu_model: orNull(v.gpu_model), gpu_count: orNull(v.gpu_count),
      region: orNull(v.region), country: orNull(v.country), notes: orNull(v.notes), website: v.website,
    };
    try {
      const r = await fetch(api(), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
      if (r.ok) { setReference((await r.json()).reference); window.scrollTo({ top: 0 }); return; }
      setError(await readError(r));
    } catch {
      setError('We could not send the form. Please check your connection and try again.');
    } finally {
      setBusy(false);
    }
  }

  const shell = (children: ReactNode) => (
    <div className="min-h-screen px-4 py-10">
      <div className="mx-auto flex max-w-2xl flex-col gap-6">
        <div className="text-center">
          <div className="text-2xl font-extrabold text-white">TensorBay</div>
          <div className="mt-1 text-xs uppercase tracking-[0.25em] text-grape-soft">GPU Cloud &amp; AI Infrastructure</div>
        </div>
        {children}
      </div>
    </div>
  );

  const text = (id: keyof typeof EMPTY, label: string, opts: { required?: boolean; type?: string; hint?: string; placeholder?: string } = {}) => (
    <FieldBox id={id} label={label} required={opts.required} hint={opts.hint}>
      <input id={`rf_${id}`} className="input" type={opts.type ?? 'text'} required={opts.required} maxLength={255}
        placeholder={opts.placeholder} value={v[id]} onChange={set(id)} />
    </FieldBox>
  );

  if (fatal) {
    return shell(
      <div className="card-glow text-center">
        <h1 className="text-xl">This link cannot be used</h1>
        <p className="mt-2 text-sm text-grape-soft" data-testid="referral-fatal">{fatal}</p>
      </div>,
    );
  }
  if (!ready) return shell(<p className="text-center text-sm text-grape-soft">Loading…</p>);
  if (reference) {
    return shell(
      <div className="card-glow text-center" data-testid="referral-done">
        <h1 className="text-xl">Thank you</h1>
        <p className="mt-2 text-sm text-grape-soft">
          We received your referral. Your reference is <b className="text-white" data-testid="referral-reference">{reference}</b>.
          A TensorBay account manager will get in touch with the contact, and we will confirm by email.
        </p>
        <button type="button" className="btn-ghost mt-4" onClick={() => { setReference(null); setV({ ...EMPTY, partner_name: v.partner_name, partner_email: v.partner_email }); }}>
          Refer another customer
        </button>
      </div>,
    );
  }

  return shell(
    <form className="flex flex-col gap-6" onSubmit={submit}>
      <div className="card-glow">
        <span className="eyebrow">REFER A CUSTOMER</span>
        <h1 className="mt-1 text-xl">{partner ? `Welcome, ${partner}` : 'Tell us about the customer you are referring'}</h1>
        <p className="mt-2 text-sm text-grape-soft">
          Share the company and a contact person. TensorBay registers your referral and an account manager takes it from there.
          Fields marked <span className="text-flamingo">*</span> are required.
        </p>
        {error && <p className="mt-3 rounded-xl bg-flamingo/10 p-3 text-sm text-flamingo" role="alert" data-testid="referral-error">{error}</p>}
      </div>

      {!code && (
        <section className="card flex flex-col gap-4">
          <span className="eyebrow">ABOUT YOU</span>
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            {text('partner_name', 'Your name or company', { required: true })}
            {text('partner_email', 'Your email', { required: true, type: 'email', hint: 'We send the confirmation here' })}
          </div>
        </section>
      )}

      <section className="card flex flex-col gap-4">
        <span className="eyebrow">THE CUSTOMER</span>
        {text('company', 'Company', { required: true })}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {text('contact_name', 'Contact name', { required: true })}
          {text('contact_email', 'Contact email', { required: true, type: 'email' })}
        </div>
        {text('phone', 'Contact phone')}
      </section>

      <section className="card flex flex-col gap-4">
        <span className="eyebrow">WHAT THEY NEED (OPTIONAL)</span>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {text('gpu_model', 'GPU model', { placeholder: 'e.g. B300' })}
          {text('gpu_count', 'Number of GPUs')}
          {text('region', 'Region', { placeholder: 'e.g. Latin America' })}
          {text('country', 'Country')}
        </div>
        <FieldBox id="notes" label="Anything else we should know">
          <textarea id="rf_notes" className="input" rows={3} maxLength={3000} value={v.notes} onChange={set('notes')} />
        </FieldBox>
        {/* Honeypot: hidden from people, filled by bots. */}
        <div aria-hidden="true" style={{ position: 'absolute', left: '-10000px' }}>
          <label htmlFor="rf_website">Website</label>
          <input id="rf_website" tabIndex={-1} autoComplete="off" value={v.website} onChange={set('website')} />
        </div>
      </section>

      <div className="flex justify-end">
        <button type="submit" className="btn-primary" data-testid="referral-submit" disabled={busy}>{busy ? 'Sending…' : 'Send referral'}</button>
      </div>
    </form>,
  );
}
