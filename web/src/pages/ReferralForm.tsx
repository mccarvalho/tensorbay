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
  partner_name: '', person_name: '', person_email: '',
  company: '', buyer_country: '', buyer_registration_number: '', ultimate_owners: '',
  contact_name: '', contact_title: '', contact_email: '', other_decision_makers: '', phone: '',
  gpu_model: '', gpu_count: '', term_months: '', region: '', country: '', expected_start: '',
  intended_use: '', discussion_status: '', tier_proposed: '', relationship: '', notes: '', website: '',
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
  const [confirmed, setConfirmed] = useState(false);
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
      partner_name: code ? null : orNull(v.partner_name),
      person_name: v.person_name.trim(), person_email: v.person_email.trim(),
      company: v.company.trim(), buyer_country: orNull(v.buyer_country), buyer_registration_number: orNull(v.buyer_registration_number),
      ultimate_owners: orNull(v.ultimate_owners),
      contact_name: v.contact_name.trim(), contact_title: orNull(v.contact_title), contact_email: v.contact_email.trim(),
      other_decision_makers: orNull(v.other_decision_makers), phone: orNull(v.phone),
      gpu_model: orNull(v.gpu_model), gpu_count: orNull(v.gpu_count), term_months: orNull(v.term_months),
      region: orNull(v.region), country: orNull(v.country), expected_start: orNull(v.expected_start),
      intended_use: orNull(v.intended_use), discussion_status: orNull(v.discussion_status),
      tier_proposed: orNull(v.tier_proposed), relationship: orNull(v.relationship),
      confirmation: confirmed, notes: orNull(v.notes), website: v.website,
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
          We received your registration. Your reference is <b className="text-white" data-testid="referral-reference">{reference}</b>.
          We will confirm by email and answer within ten business days of a complete registration.
        </p>
        <button type="button" className="btn-ghost mt-4" onClick={() => { setReference(null); setV({ ...EMPTY, partner_name: v.partner_name, person_name: v.person_name, person_email: v.person_email }); }}>
          Register another buyer
        </button>
      </div>,
    );
  }

  const area = (id: keyof typeof EMPTY, label: string, opts: { required?: boolean; hint?: string; rows?: number } = {}) => (
    <FieldBox id={id} label={label} required={opts.required} hint={opts.hint}>
      <textarea id={`rf_${id}`} className="input" rows={opts.rows ?? 2} required={opts.required} maxLength={1000}
        value={v[id]} onChange={set(id)} />
    </FieldBox>
  );

  return shell(
    <form className="flex flex-col gap-6" onSubmit={submit}>
      <div className="card-glow">
        <span className="eyebrow">REGISTER A BUYER</span>
        <h1 className="mt-1 text-xl">{partner ? `Welcome, ${partner}` : 'Register a buyer with TensorBay'}</h1>
        <p className="mt-2 text-sm text-grape-soft">
          This is the Registration form of the Referral Agreement (Schedule A). TensorBay answers within ten business days of
          receiving a <b className="text-white">complete</b> Registration, so please fill in every field marked{' '}
          <span className="text-flamingo">*</span>. The buyer contracts and pays TensorBay directly.
        </p>
        {error && <p className="mt-3 rounded-xl bg-flamingo/10 p-3 text-sm text-flamingo" role="alert" data-testid="referral-error">{error}</p>}
      </div>

      <section className="card flex flex-col gap-4">
        <span className="eyebrow">ABOUT YOU</span>
        {!code && text('partner_name', 'Your company', { required: true })}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {text('person_name', 'Your name', { required: true, hint: 'The person at your company making this referral' })}
          {text('person_email', 'Your email', { required: true, type: 'email', hint: 'We send the confirmation here' })}
        </div>
      </section>

      <section className="card flex flex-col gap-4">
        <span className="eyebrow">THE BUYER</span>
        {text('company', 'Buyer legal name', { required: true })}
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {text('buyer_country', 'Country of incorporation', { required: true })}
          {text('buyer_registration_number', 'Registration number', { required: true, hint: 'Company registration or tax ID' })}
        </div>
        {area('ultimate_owners', 'Ultimate owner(s) and headquarters', { hint: 'To the extent you know them' })}
        <span className="label mt-2">Decision-makers</span>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          {text('contact_name', 'Main contact name', { required: true })}
          {text('contact_title', 'Title', { required: true })}
          {text('contact_email', 'Email', { required: true, type: 'email' })}
        </div>
        {area('other_decision_makers', 'Other decision-makers', { hint: 'One per line: name, title, email' })}
        {text('phone', 'Main contact phone')}
      </section>

      <section className="card flex flex-col gap-4">
        <span className="eyebrow">THE REQUIREMENT</span>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          {text('gpu_model', 'GPU model', { required: true, placeholder: 'e.g. B300' })}
          {text('gpu_count', 'Number of GPUs or nodes', { required: true })}
          {text('term_months', 'Term (months)', { required: true })}
          {text('region', 'Deployment region', { required: true, placeholder: 'e.g. Latin America' })}
          {text('country', 'Deployment country')}
          {text('expected_start', 'Expected start', { required: true, placeholder: 'e.g. 2027-03' })}
        </div>
        {area('intended_use', 'Intended use and end users of the capacity', { required: true })}
        {area('discussion_status', 'Status of discussions and expected signing date', { required: true })}
      </section>

      <section className="card flex flex-col gap-4">
        <span className="eyebrow">YOUR ROLE AND CONFIRMATIONS</span>
        <FieldBox id="tier_proposed" label="Fee tier proposed" required
          hint="Introduction (3%): you introduce the buyer and TensorBay takes it forward. Full Support (5%): you also perform the Full Support activities of the agreement.">
          <select id="rf_tier_proposed" className="input" required value={v.tier_proposed} onChange={set('tier_proposed')}>
            <option value="">Select…</option>
            <option value="Introduction">Introduction (3%)</option>
            <option value="Full Support">Full Support (5%)</option>
          </select>
        </FieldBox>
        {area('relationship', 'Any relationship between you (or your affiliates, owners or staff) and the buyer', { required: true, hint: 'Write "none" if there is none' })}
        <label className="flex items-start gap-2 text-sm text-grape-soft" htmlFor="rf_confirmation">
          <input id="rf_confirmation" type="checkbox" required checked={confirmed} onChange={(e) => setConfirmed(e.target.checked)} />
          <span>I confirm that the buyer is not a restricted or sanctioned party, that there is no prohibited end use, and that the buyer will contract and pay TensorBay directly. <span className="text-flamingo">*</span></span>
        </label>
        {area('notes', 'Anything else we should know', { rows: 3 })}
        {/* Honeypot: hidden from people, filled by bots. */}
        <div aria-hidden="true" style={{ position: 'absolute', left: '-10000px' }}>
          <label htmlFor="rf_website">Website</label>
          <input id="rf_website" tabIndex={-1} autoComplete="off" value={v.website} onChange={set('website')} />
        </div>
      </section>

      <div className="flex justify-end">
        <button type="submit" className="btn-primary" data-testid="referral-submit" disabled={busy}>{busy ? 'Sending…' : 'Send registration'}</button>
      </div>
    </form>,
  );
}
