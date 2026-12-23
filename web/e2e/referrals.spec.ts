import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

// Referral register and the 3% partnership agreement; MSA date and availability line on the opportunity form.
const BASE = process.env.E2E_BASE_URL ?? 'https://dev.crm.tensorbay.io';
const tokens = JSON.parse(readFileSync('/tmp/e2e_tokens.json', 'utf8'));
const auth = { Authorization: `Bearer ${tokens.id}` };
test.use({ viewport: { width: 1800, height: 1300 } });

test('register a referral and download its agreement', async ({ page, playwright }) => {
  const api = await playwright.request.newContext();
  const stamp = Date.now();
  const name = `[E2E] Referral ${stamp}`;
  try {
    await page.addInitScript((sess) => {
      localStorage.setItem('neocloud.session', JSON.stringify(sess));
    }, { accessToken: tokens.access, idToken: tokens.id, refreshToken: tokens.refresh, expiresAt: Date.now() + 3600_000 });
    await page.goto(`${BASE}/referrals`, { waitUntil: 'networkidle' });
    await page.getByTestId('new-referral-btn').click();
    await page.locator('#rf_name').fill(name);
    await page.locator('#rf_legal_name').fill(`E2E Partner ${stamp} Ltda`);
    await page.locator('#rf_company_form').fill('limited company');
    await page.locator('#rf_jurisdiction').fill('Brazil');
    await page.locator('#rf_signatory_name').fill('Joana Silva');
    await page.locator('#rf_signatory_title').fill('Director');
    await page.getByTestId('referral-save').click();
    const row = page.getByRole('row', { name: new RegExp(`E2E Partner ${stamp}`) });
    await expect(row).toBeVisible();
    const id = (await (await api.get(`${BASE}/v1/sales/referrals`, { headers: auth })).json()).find((r: { name: string }) => r.name === name).id;
    // The single button files the agreement in Drive (mocked here so the test leaves nothing in the real Drive).
    await page.route('**/agreement/drive', (route) => route.fulfill({ json: { file_name: 'TB-PARTNER-X.docx', drive_url: null } }));
    const [req] = await Promise.all([page.waitForRequest(`**/v1/sales/referrals/${id}/agreement/drive`), page.getByTestId(`agreement-${id}`).click()]);
    expect(req.method()).toBe('POST');
    // The agreement itself is still generated from the same data.
    const doc = await api.get(`${BASE}/v1/sales/referrals/${id}/agreement`, { headers: auth });
    expect(doc.headers()['content-disposition']).toMatch(/TB-PARTNER-.*\.docx/);
    // The referral can be picked on a deal.
    const people = await (await api.get(`${BASE}/v1/sales/people`, { headers: auth })).json();
    expect(people.some((p: { id: string; type: string }) => p.id === id && p.type === 'FINDER')).toBe(true);
    await api.patch(`${BASE}/v1/sales/referrals/${id}`, { headers: auth, data: { status: 'INACTIVE' } });  // reps cannot be deleted
  } finally {
    await api.dispose();
  }
});
