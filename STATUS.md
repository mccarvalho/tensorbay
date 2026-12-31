# NeoCloud — Status

_Last updated: 2026-12-23_

## Current state (2026-12-16)

**Prod** runs API image `f8c7d82`, Alembic head `f4a5b6c7d8e9`.
**Prod rolled out on 2026-12-23**, then again the same day with referral inbound by email/form (API image `3bd091f`, Alembic head `a2b3c4d5e6f7`, web built from `3bd091f`; snapshots `pre-supplychain-20261223` and `pre-referral-inbound-20261223`). First rollout: (API image `7ee608b`, Alembic head `f0a1b2c3d4e5`, web built from `579b1e2`, SUPPLY_CHAIN Cognito group created, REFERRAL v2 template in the prod KB, Aurora cluster snapshot `pre-supplychain-20261223` taken before the migrations). Not loaded in prod: DEP-001 / Positivo order, price ranges on the availability lines. The rollout order below was followed; keep it for reference:
it waits for the user's "pode subir".

| | Dev | Prod |
|---|---|---|
| Web | https://dev.crm.tensorbay.io | https://crm.tensorbay.io |
| AWS account | 369607683065 | 104005344884 |
| ECS | `neocloud-dev-cluster` / `neocloud-dev-api` | `neocloud-prod-cluster` / `neocloud-prod-api` |
| Logs | `/neocloud-dev/ecs/api` | `/neocloud-prod/ecs/api` |

Rule: everything goes to dev first; prod only after explicit approval.

### Features added since the October notes below

**Sales pipeline**
- 5 macro stages with substages (deal stores only the substage), departments, inventory-lane view, On Hold / Lost.
  Commission trigger = Won / Support & SLA / Renewal. `escrow_required=false` skips the Payment substages.
- "+ New Opportunity" also from Customers and Leads. Wide two-column opportunity form.
- Availability summary on the pipeline page and a "View availability" modal (`components/AvailabilitySummary.tsx`).
- Capacity Check (opportunity form) counts stock, supply orders **and** the availability list
  (immediate lines = available now; dated lines = coming), with site, supplier and month.

**Commercial rules**
- GPU quantities in multiples of 8 (whole servers) on create/edit (older deals still list).
- Minimum order 32 servers (256 GPUs). Below it: `min_order_status=PENDING`, cannot pass Proposal/PoC and no
  MSA / Order Form / Escrow / Contract until an admin approves (`POST /v1/sales/opportunities/{id}/approve-minimum`).
  An admin saving a small order approves it; changing the quantity asks again. Pre-existing small deals were grandfathered.
- Rate card (`rate_card` table, `GET /v1/pricing/rate-card`, admin-only `PATCH`): B300 / B200 / GB300 at 36 and 60
  months with 35% / 65% upfront, VR200 at 36 / 60 months with 40%. The opportunity form shows the list price and can fill the MRR.

**Availability list** (Capacity page, `capacity_availability`, `/v1/capacity/availability`)
- GPU model, cooling, GPUs or racks, site, **supplier**, month (blank = immediate), total, available, optional price override.
- "Copy as text" (`/v1/capacity/availability/text`) gives the customer-facing list with rate-card prices.
  The supplier is internal and is **not** in that text.
- Official list loaded 2026-12-01 (dev and prod). Backup of the previous prod list:
  `~/Desktop/prod_availability_backup_2026-12-01.json.txt`.

**Documents** (`app/neocloud/domains/documents/`)
- MSA, Schedule A Order Form, Schedule D-1 Escrow and NDA are the **V4 standard forms filled in**, never rewritten
  (templates in S3 `kb/templates/`, loaded with `app/scripts/ingest_kb.py`). Proposal / PoC / LOI / Acceptance /
  Contract are AI drafts (Bedrock Nova 2 Lite) rendered to DOCX.
- Platform, Quantity (with CPUs), Per node/rack, Compute fabric and Storage come from `gpu_specs.py`, which mirrors
  the TensorBay spec sheets in `KB TensorBay/GPU-Specs` (`tests/test_gpu_specs.py` checks every figure against the
  PDFs when `TB_GPU_SPECS` is set). GB300 has no sheet yet and falls back to the model. `node_spec` on the
  opportunity overrides the line.
- Everything filled from CRM data is **bold**. Dates in documents are MM/DD/YYYY (UI too, `web/src/dates.ts`).
- Delivery & Payment fields on the opportunity (first/latest delivery, upfront %, payment structure A–D);
  rate reconciled so GPUs × hours × rate = Committed Value.
- Files go to Google Drive `Clients/<customer>/<YYYY-MM-short name>/<doc type>/`. Folder creation is serialized
  (Postgres advisory lock + in-process lock), so documents generated together share one folder; if duplicates
  exist the oldest is used.
- Customer Order Form intake link (`/intake/:token`, 14 days, single use) with an e-mail alert to the deal owner.

**UI**
- Modals render in a portal (always above the header), have an opaque background and close only with X / Cancel / Esc.

### Supply Chain: deployments (dev only, waiting for approval to go to prod)

Tracks the GPUs TensorBay buys, from the energy / data center contract to the first token. Role `SUPPLY_CHAIN`
(Cognito group, `infra/terraform/modules/identity`). Commercial roles see only the availability list (GPUs, site, month).
- **Deployments** (`app/neocloud/domains/deployments/`, `/v1/deployments`, web `/deployments`): one per purchase
  (`DEP-001` = B300 Air, 64 servers, Brazil #1: Supermicro / Positivo / Bull / Ascenty). Parties, a checklist of
  milestones templated per type with the contract clause of each step (Positivo and Ascenty contracts), costs, purchase
  orders, updates. Phase and health are derived; the 6 to 13 month delivery window starts at the last of order
  confirmation, installment 1 paid and homologation.
- **Permissions**: `deployment.read`, `deployment.write`, `supply.cost.read` (costs: Supply Chain, Finance, admins only;
  Finance also writes). Supplier, purchase prices and carrier/tracking are masked server-side for other roles.
- **Availability link**: a deployment with a commercial release date owns one availability line (managed, read-only
  by hand; 409 on manual edit). RFS done = available now; cancelled or no date = line removed (blocked while signed deals hold it).
- **Signing takes the GPUs** (`domains/sales/commitment.py`): from SIGNED on a deal holds its GPUs; the stage move asks for the
  availability line (suggestion by GPU model), is blocked (409) if the line lacks capacity, and the units come back if the
  deal goes before SIGNED, is LOST or deleted. ON_HOLD keeps them.
- **Inventory handover** (deployment tab Inventory, `POST /v1/deployments/{id}/handover`): CSV `server_serial,gpu_serial[,rack]`
  creates Datacenter > Cluster `CL-DEP-xxx` > Racks > Servers > GPUs; GPUs held by signed deals are ALLOCATED, the rest AVAILABLE.
  Purchase costs are never copied. One handover per deployment (409 after).
- **Payments**: marking "Installment 1/2 paid" pays the linked cost line and the reverse; PTAX helper in the cost form.
  Lot shipment data (carrier, tracking, shipped, received at the DC) closes Delivered in Manaus / Shipped / Received at DC.
- **Drive**: `POST /v1/deployments/{id}/drive-folder` finds or creates `Supply Chain/<code name>/{General, <party>...}`.
- **Hidden by default** (flag `VITE_SHOW_LEGACY=1` restores): Reservations, Catalog & Pricing, Contracts, Capacity > Incoming.
  Nav is grouped Commercial / Supply Chain / Operations / Admin; Procurement and Pricing (rate card) have their own pages.
- Migrations: `a5b6c7d8e9f0` (deployments), `b6c7d8e9f0a1` (deal availability line + held units), `c7d8e9f0a1b2` (lot shipment).

**To take it to prod** (after approval), in this order: (1) `terraform apply -target=module.identity.aws_cognito_user_group.rbac`
with `backend-prod.hcl` / `envs/prod.tfvars`; (2) copy the dev image to prod ECR and run the 6 migrations (`a5b6…` to `f0a1…`); (3) force a new
deployment; (4) build and sync the prod web; (5) load DEP-001 and the Positivo order (`POST /v1/deployments`,
`POST /v1/capacity/orders` with `deployment_id`) and set the Positivo supplier tier to ASSEMBLER; (6) upload the v2 referral form to the prod KB (`aws s3 cp ... s3://<prod data bucket>/kb/templates/REFERRAL.docx`); (7) remove the
"Prod E2E Oracle" test supplier only with the user's OK.

### Also in dev only: email to lead and the sales-meeting adjustments

- **Email to Lead** (`d8e9f0a1b2c3`): the Email tab has "Assign to lead" (existing lead or a new one from the email, no customer created).
  Emails of an open lead follow it automatically (`lead_emails`) and move to the customer's timeline on conversion.
- **Leads**: edit every field, delete (not when converted; emails that came from the Email tab return to its queue).
- **Opportunity** (`e9f0a1b2c3d4`): AE, AM and Referral (a FINDER rep, registered from the form via `POST /v1/sales/referrals`; `GET /v1/sales/people`);
  commission-from-opportunity defaults to them. **Price per GPU-hour** with MRR = GPUs x price x 730 h calculated on the server.
  **Payment** (Unpaid / Partial / Paid + amount + date) is a separate field, not a stage.
- **Availability list**: min and max price per GPU-hour (`/v1/capacity/availability/price-range`: a new deal starts at the maximum;
  below the minimum it is PENDING until an admin approves, `POST .../approve-price`, and cannot pass the proposal or get commitment documents),
  Inventory data center link and address (the data center now has street, city, state, postal code, country). Lines managed by a deployment allow editing prices and address only.

### Documents filled from the new fields (dev only)

- **Order Form / MSA / Escrow / NDA** now also fill: the Rate (exactly the price per GPU-hour), the MSA date (new `msa_date` on the
  opportunity, set when the deal reaches SIGNED, editable), the Order Effective Date, the 30th-Business-Day cutoff and the 5th-Business-Day
  receipt deadline (`documents/businessdays.py`: Monday to Friday without US federal holidays; marked `[draft]`), the remaining-payment
  installments (A and C monthly, B quarterly, D none; marked `[draft]`), the facility (full address of the data center of the availability
  line chosen on the opportunity), TensorBay's account manager in the Escrow contacts, the Escrow B.2 amounts (committed, paid, outstanding),
  TensorBay's bank in the Order Form payment instructions (JPMorgan Chase, routing and account in `deal.TENSORBAY`; SWIFT CHASUS33 added later; everything about the
  escrow stay blank) and the NDA Effective Date. With no MSA date those dates stay blank.
- **Referral Agreement** (v2, flat 3%): `GET /v1/sales/referrals/{id}/agreement` (DOCX) and `POST .../agreement/drive` (`Referrals/<partner>/`).
  The partner card (Commercial > Referrals) holds legal name, form, jurisdiction, registration, address and signatory (`f0a1b2c3d4e5`).
  The v2 form must be in the KB of each environment: `kb/templates/REFERRAL.docx` (dev done; the v1 is archived in `kb/archive/`).
- AI drafts (Proposal, PoC, LOI, Acceptance, Contract) get the price, payment, facility, AM and AE; referral, supplier, costs and price ranges are never sent.

### Deploying (what was done for each release)
1. Push `main` → CD builds the dev API image (tag = full commit SHA) and deploys dev web.
2. Dev migration: one-off ECS `run-task` with command `alembic upgrade head` and `EMAIL_SYNC_ENABLED=false`.
3. Prod API: `crane copy` the dev image to prod ECR `:latest` and `:<sha7>` (check the digests match), run the
   migration the same way in prod, then `aws ecs update-service --force-new-deployment`.
4. Prod web: `npm run build` with `VITE_ENVIRONMENT=prod VITE_AI_DOCS=1` and the prod Cognito domain/client,
   check `dist/` has no dev references, `s3 sync` to `neocloud-prod-web` (assets immutable, `index.html` no-cache),
   CloudFront invalidation on `E2EWEX6G3O7NMX`.

### Open items
- Bull scope and cost (proposal pending) and the Ascenty Service Request (contracted kW, monthly fee, setup fee) are not available.
- Legal entities: Positivo bills TensorBay Tecnologia Ltda (Manaus); the Ascenty MSA is with TensorBay Technology LLC.
- "Ascenty B300 512 GPUs May 2027" in the availability list looks early against the 6 to 13 month delivery window.
- Dev still has the `[TEST]` deployment DEP-002 (cancelled) and its `TST...` inventory rows; no delete for deployments yet.
- Not built on purpose: e-mail alerts, Gantt, cloud-provider flow beyond its short checklist.
- Lead attribution: leads carry only a channel (`source`); no UTM / campaign is captured yet.
- Foxgaroo opportunity MRR in prod (~US$ 67 per GPU-hour) looks wrong.
- Claude on Bedrock blocked by the Marketplace payment instrument; Nova 2 Lite is used meanwhile.
- Dev and prod Drive roots share the "CRM TensorBay" folder; old `[E2E]` duplicates remain in dev.
- GB300 spec sheet missing; multi-tranche Order Forms not modelled (single tranche row).
- VR200 racks are counted as 72 GPUs in the capacity check; confirm.

---

# Earlier notes (2026-10-17)

## TL;DR — the full application is live

| Layer | URL / Resource | Status |
|-------|----------------|--------|
| **Frontend (web UI)** | https://d22xy9yyfwju3n.cloudfront.net | ✅ Live (CloudFront + S3) |
| **API (backend)** | via CloudFront (same-origin) + ALB | ✅ Live (ECS Fargate) |
| **Database** | Aurora PostgreSQL (27 tables) | ✅ Migrated |
| **SSO** | Cognito + Google Workspace federation | ✅ Handshake validated |
| **Admin portal** | `/admin` (SUPER_ADMIN only) | ✅ Invite + role management |
| **AI documents** | Bedrock Claude | ⚠️ Disabled in UI until 1 console form (see below) |

Everything was validated end-to-end: the SPA loads over HTTPS, SPA routing works,
SSO redirects to Google, a full authenticated CRUD round-trip succeeded, and the
admin portal invites users + assigns roles (RBAC enforced: non-admins get 403).

## Access control & the admin portal (NEW)

- **10 roles** (Cognito groups): SUPER_ADMIN, EXECUTIVE, SALES_MANAGER, SALES,
  FINANCE, OPERATIONS_MANAGER, OPERATIONS, CLOUD_ADMIN, CUSTOMER_ADMIN, CUSTOMER_USER.
- **Admin portal** at `/admin` (visible only to SUPER_ADMIN): list users, **invite
  by email** (they get a Cognito invite + sign in with Google SSO), assign/remove
  roles, enable/disable, and delete. Backed by `/v1/admin/*`, audited, and guarded
  by the `USER_ADMIN` permission.
- To bootstrap: your own Google-SSO user needs the SUPER_ADMIN group once (via the
  AWS Cognito console or CLI). After that you can manage everyone from the portal.

## What was built this session (the frontend)

A React + Vite + TypeScript SPA under `web/`, styled with the **TensorBay brand**
(deep-purple dark theme + cyan/purple accents from the Commission Plan deck, and the
official logo from tensorbay.io). It has:

- **Login** with "Sign in with Google" (Cognito hosted UI, PKCE auth-code flow)
- **Executive dashboard** (KPI cards in the deck's big-number layout)
- **Domain screens**: Customers, Contracts, Inventory, Capacity, Reservations
- **AI Documents** screen (MSA/LOI/Proposal/Contract generation + approve/reject)

Hosted on **S3 + CloudFront** (new Terraform module `modules/frontend`), with
**CI/CD** (`.github/workflows/cd-web.yml`) that auto-deploys on `web/**` pushes.

## ⚠️ ACTION REQUIRED FROM YOU (3 items)

### 1. Enable the Anthropic model (unblocks AI document generation)
The AI feature is fully wired but returns 500 because of a one-time AWS requirement.
The ECS logs show:
> `Model use case details have not been submitted for this account. Fill out the
> Anthropic use case details form before using the model.`

**Do this:** AWS Console → **Bedrock** (region **us-east-2**) → **Model access** →
Anthropic Claude → **submit the "use case details" form**. Wait ~15 minutes.
After that, `POST /v1/documents/generate` (and the AI Documents screen) will work
with no code changes. _(This is the only thing standing between you and working AI docs.)_

### 2. Rotate the Google OAuth client secret
The Google client secret was shared in chat, so treat it as exposed. In the
**Google Cloud Console → Credentials**, regenerate the client secret, then update it:
```bash
# edit infra/terraform/terraform.tfvars  -> google_oidc_client_secret = "NEW_SECRET"
cd infra/terraform && terraform apply
```
_(The creds now live in the gitignored `terraform.tfvars`, which also fixed an
earlier bug where the Google IdP was destroyed/recreated on every apply.)_

### 3. Confirm the Google consent screen is "Internal"
Google Cloud Console → **OAuth consent screen** → **User type = Internal**. This
restricts sign-in to your Google Workspace org only (otherwise any Google account
could authenticate).

## Try it now

1. Open **https://d22xy9yyfwju3n.cloudfront.net**
2. Click **Sign in with Google** → authenticate with your Workspace account
3. You'll land on the executive dashboard; navigate to Customers and create one
4. (AI Documents will work after item #1 above)

## Where things live

- Frontend: `web/` (see `web/README.md`)
- Backend: `app/` (see `app/README.md`)
- Infra: `infra/terraform/` (see `infra/terraform/README.md`)
- CI/CD: `.github/workflows/` — `ci.yml`, `cd.yml` (API), `cd-web.yml` (frontend)

## Notes / smaller follow-ups (non-blocking)

- The model `claude-sonnet-4-5` is marked **LEGACY** by AWS (still works). Consider
  bumping `bedrock_model_id` to an ACTIVE model later (one-line tfvars change).
- The API is **HTTP** (no custom domain/TLS on the ALB yet). For production, add an
  ACM cert + HTTPS listener and a custom domain. The frontend is already HTTPS via
  CloudFront.
- CRM/ERP/e-sign integrations remain future Secrets Manager placeholders, as planned.

## Referral Agreement (official template) and Registration (Schedule A)

- `REFERRAL.docx` in the KB is the "Official Template" (3% Introduction / 5% Full Support, 24 months, Registration at crm@tensorbay.io); the flat-3% v2 is archived as `kb/archive/REFERRAL_v2_flat3.docx`.
- A partner Registration (`leads.referral_registration`, `referral_reg_status`) follows the contract: complete -> ten business days (US federal holidays) -> accept / decline / ask for more information; silence = deemed accepted at 3%; protection 24 months. The check runs in the email loop (`run_referral_sweep`).
- Who made the indication: `leads.referral_person_*`, `referral_contacts` (people at the partner, confirmed by a manager when only the domain matched); copied to the opportunity with the confirmed tier.

## E-signature (DocuSign)

- Connection in Admin (`esign_connections`: integration key, user, account, RSA key encrypted like the Gmail tokens, who signs for TensorBay). Sandbox = `demo`, production = `production` (DocuSign go-live review needed before production).
- One envelope per document (`signature_envelopes`), signers in parallel. `esign/prepare.py` reads each DOCX at send time: finds the signature blocks (two-column forms, three-party escrow, NDA, appended signature page when there is none) and adds invisible anchors `/sn<N>/` (signature), `/dt<N>/` (date) and `/in<N>/` in every footer (initials on every page). N = 1 TensorBay, 2 other party, 3 escrow agent. Stored templates and documents are not changed.
- Status: each envelope carries its own private webhook (`/v1/public/esign/webhook/<id>?t=<token>`); the CRM re-reads the envelope from DocuSign (the request body is never trusted). `refresh_open` in the email loop is the safety net. On completion: signed PDF + certificate in S3, signed copy in Drive next to the document (`Referrals/<partner>/` for agreements), a note on the customer timeline.
- TensorBay signs through the CEO, Mauricio Cesar de Carvalho (`documents/signatory.py` corrects the name, title and signature-block email in every filled form; the stored templates still print the previous signatory).
- Not yet verified against DocuSign itself (no account connected): anchor placement of the initials/signature tabs must be checked in the sandbox with a real envelope.

