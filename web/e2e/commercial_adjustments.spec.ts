import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

// Meeting adjustments: price per GPU-hour and MRR, availability price range, referral, paid, lead edit/delete.
const BASE = process.env.E2E_BASE_URL ?? 'https://dev.crm.tensorbay.io';
const tokens = JSON.parse(readFileSync('/tmp/e2e_tokens.json', 'utf8'));
const auth = { Authorization: `Bearer ${tokens.id}` };
test.use({ viewport: { width: 1800, height: 1300 } });

test('price range proposes the maximum, MRR is calculated, referral and paid are saved; lead can be edited and deleted', async ({ page, playwright }) => {
  const api = await playwright.request.newContext();
  const stamp = Date.now();
  const line = await (await api.post(`${BASE}/v1/capacity/availability`, { headers: auth, data: {
    gpu_model: 'H200', site: `E2E range ${stamp}`, total_qty: 800, available_qty: 800, min_price_per_gpu_hour: 2, max_price_per_gpu_hour: 4,
    address: 'Rua E2E, 1, Sao Paulo, Brazil' } })).json();
  const cust = await (await api.post(`${BASE}/v1/customers`, { headers: auth, data: { legal_name: `[E2E] Adjust ${stamp}`, status: 'PROSPECT' } })).json();
  const lead = await (await api.post(`${BASE}/v1/leads`, { headers: auth, data: { name: 'E2E Edit Me', email: `e2e-edit-${stamp}@example.com` } })).json();
  let oppId: string | null = null;
  try {
    await page.addInitScript((sess) => {
      localStorage.setItem('neocloud.session', JSON.stringify(sess));
    }, { accessToken: tokens.access, idToken: tokens.id, refreshToken: tokens.refresh, expiresAt: Date.now() + 3600_000 });

    await page.goto(`${BASE}/customers/${cust.id}`, { waitUntil: 'networkidle' });
    await page.getByTestId('customer-new-opportunity').click();
    await page.locator('#opp_short').fill('E2E Price');
    await expect(page.getByTestId('price-range')).toContainText('max US$ 4.00');
    await expect(page.locator('#opp_price')).toHaveValue('4');            // proposed at the maximum
    await expect(page.locator('#opp_mrr')).toHaveValue('23360');          // 8 GPUs x 4 x 730
    await page.locator('#opp_price').fill('1.5');
    await expect(page.getByTestId('below-min')).toBeVisible();            // under the minimum: needs an admin
    await page.locator('#opp_price').fill('3');
    await expect(page.locator('#opp_mrr')).toHaveValue('17520');
    // Referral registered from the form.
    await page.locator('#opp_ref').selectOption('__new');
    await page.locator('#opp_ref_name').fill(`E2E Partner ${stamp}`);
    await page.getByRole('button', { name: 'Register' }).click();
    await expect(page.locator('#opp_ref option:checked')).toContainText(`E2E Partner ${stamp}`);
    await page.getByTestId('opp-payment').selectOption('PARTIAL');
    await page.locator('#opp_paid_amt').fill('5000');
    await page.getByRole('button', { name: 'Create Opportunity' }).click();
    await expect.poll(async () => {
      const all = await (await api.get(`${BASE}/v1/sales/opportunities?limit=200`, { headers: auth })).json();
      const o = all.find((x: { customer_id: string }) => x.customer_id === cust.id);
      oppId = o?.id ?? null;
      return o ? `${Number(o.price_per_gpu_hour)}|${Number(o.expected_mrr)}|${o.payment_status}|${Number(o.paid_amount)}|${!!o.referral_id}` : '';
    }).toBe('3|17520|PARTIAL|5000|true');

    // The availability line shows its range and address.
    await page.goto(`${BASE}/capacity`, { waitUntil: 'networkidle' });
    await expect(page.getByText(`E2E range ${stamp}`).first()).toBeVisible();
    const lineRow = page.getByRole('row', { name: new RegExp(`E2E range ${stamp}`) });
    await expect(lineRow.getByTestId('line-range')).toContainText('max 4.00');
    await expect(lineRow.getByTestId('line-address')).toContainText('Rua E2E');

    // Lead: edit, then delete.
    await page.goto(`${BASE}/leads`, { waitUntil: 'networkidle' });
    await page.getByRole('row', { name: new RegExp(`e2e-edit-${stamp}`) }).getByRole('button', { name: 'Open' }).click();
    await page.getByTestId('lead-edit').click();
    await page.locator('#el_name').fill('E2E Edited');
    await page.getByTestId('lead-edit-save').click();
    await expect.poll(async () => (await (await api.get(`${BASE}/v1/leads/${lead.id}`, { headers: auth })).json()).name).toBe('E2E Edited');
    await page.getByRole('button', { name: 'Cancel' }).waitFor({ state: 'detached' });
    page.once('dialog', (d) => { void d.accept(); });
    await page.getByTestId('lead-delete').click();
    await expect.poll(async () => (await api.get(`${BASE}/v1/leads/${lead.id}`, { headers: auth })).status()).toBe(404);
  } finally {
    if (oppId) await api.delete(`${BASE}/v1/sales/opportunities/${oppId}`, { headers: auth });
    await api.delete(`${BASE}/v1/capacity/availability/${line.id}`, { headers: auth });
    await api.delete(`${BASE}/v1/customers/${cust.id}`, { headers: auth });
    await api.delete(`${BASE}/v1/leads/${lead.id}`, { headers: auth });
    await api.dispose();
  }
});
