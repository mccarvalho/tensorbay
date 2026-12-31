import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

// A referral partner indicates a customer through the public form (private link with the partner code).
const BASE = process.env.E2E_BASE_URL ?? 'https://dev.crm.tensorbay.io';
const tokens = JSON.parse(readFileSync('/tmp/e2e_tokens.json', 'utf8'));
const auth = { Authorization: `Bearer ${tokens.id}` };
test.use({ viewport: { width: 1600, height: 1200 } });

test('public referral form creates a lead credited to the partner', async ({ page, playwright }) => {
  const api = await playwright.request.newContext();
  const stamp = Date.now();
  let partnerId = '';
  let leadId = '';
  try {
    const partner = await (await api.post(`${BASE}/v1/sales/referrals`, {
      headers: auth, data: { name: `[E2E] Referral Inbound ${stamp}`, email: 'success@simulator.amazonses.com' } })).json();
    partnerId = partner.id;
    expect(partner.referral_code).toMatch(/^REF-/);
    await api.patch(`${BASE}/v1/sales/referrals/${partnerId}`, { headers: auth, data: { email: 'success@simulator.amazonses.com' } });

    // No login: the page only needs the link.
    await page.goto(`${BASE}/refer/${partner.referral_code}`, { waitUntil: 'networkidle' });
    await expect(page.getByRole('heading', { name: /Welcome, \[E2E\] Referral Inbound/ })).toBeVisible();
    await page.locator('#rf_person_name').fill('Pat Partner');
    await page.locator('#rf_person_email').fill('success@simulator.amazonses.com');
    await page.locator('#rf_company').fill(`E2E Referred Co ${stamp}`);
    await page.locator('#rf_buyer_country').fill('USA');
    await page.locator('#rf_buyer_registration_number').fill('DE-123456');
    await page.locator('#rf_contact_name').fill('Rita Referred');
    await page.locator('#rf_contact_title').fill('CTO');
    await page.locator('#rf_contact_email').fill(`rita.${stamp}@example.com`);
    await page.locator('#rf_gpu_model').fill('B300');
    await page.locator('#rf_gpu_count').fill('64');
    await page.locator('#rf_term_months').fill('36');
    await page.locator('#rf_region').fill('North America');
    await page.locator('#rf_expected_start').fill('2027-03');
    await page.locator('#rf_intended_use').fill('LLM training for the buyer');
    await page.locator('#rf_discussion_status').fill('Term sheet expected next month');
    await page.locator('#rf_tier_proposed').selectOption('Full Support');
    await page.locator('#rf_relationship').fill('None');
    await page.locator('#rf_confirmation').check();
    await page.getByTestId('referral-submit').click();
    await expect(page.getByTestId('referral-done')).toBeVisible();
    await expect(page.getByTestId('referral-reference')).toHaveText(/^RF-[0-9A-F]{8}$/);

    const leads = await (await api.get(`${BASE}/v1/leads?q=rita.${stamp}`, { headers: auth })).json();
    expect(leads).toHaveLength(1);
    leadId = leads[0].id;
    expect(leads[0].referral_id).toBe(partnerId);
    expect(leads[0].referral_pending).toBe(false);
    expect(leads[0].source).toBe('referral_form');
    expect(leads[0].gpu_count).toBe(64);
    expect(leads[0].referral_reg_status).toBe('PENDING');  // complete: the ten business days run
    expect(leads[0].referral_tier_proposed).toBe('FULL_SUPPORT');
    expect(leads[0].referral_person_name).toBe('Pat Partner');

    // A wrong link says so.
    await page.goto(`${BASE}/refer/REF-NOPE-0000`, { waitUntil: 'networkidle' });
    await expect(page.getByTestId('referral-fatal')).toBeVisible();
  } finally {
    if (leadId) await api.delete(`${BASE}/v1/leads/${leadId}`, { headers: auth });
    if (partnerId) await api.patch(`${BASE}/v1/sales/referrals/${partnerId}`, { headers: auth, data: { status: 'INACTIVE' } });
    await api.dispose();
  }
});
