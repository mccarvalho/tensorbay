import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

// Deployment detail: payment step pays its cost, PTAX helper, Inventory tab and Drive button.
const BASE = process.env.E2E_BASE_URL ?? 'https://dev.crm.tensorbay.io';
const tokens = JSON.parse(readFileSync('/tmp/e2e_tokens.json', 'utf8'));
const auth = { Authorization: `Bearer ${tokens.id}` };

test('payment step pays its cost line; inventory tab and drive button are there', async ({ page, playwright }) => {
  const api = await playwright.request.newContext();
  const dep = await (await api.post(`${BASE}/v1/deployments`, { headers: auth, data: {
    name: `[E2E] Flows ${Date.now()}`, gpu_model: 'HGX B300', cooling: 'AIR', units: 2, country: 'Brazil', site_label: 'E2E DC',
    purchase_total_usd: 1000000, first_installment_pct: 40 } })).json();
  await page.addInitScript((sess) => {
    localStorage.setItem('neocloud.session', JSON.stringify(sess));
  }, { accessToken: tokens.access, idToken: tokens.id, refreshToken: tokens.refresh, expiresAt: Date.now() + 3600_000 });
  await page.goto(`${BASE}/deployments/${dep.id}`, { waitUntil: 'networkidle' });

  // Marking "Installment 1 paid" done pays the 40% cost line.
  const row = page.getByTestId('ms-P1_PAID');
  await row.getByRole('combobox').selectOption('DONE');
  await expect.poll(async () => {
    const d = await (await api.get(`${BASE}/v1/deployments/${dep.id}`, { headers: auth })).json();
    return d.costs.find((c: { milestone_code: string }) => c.milestone_code === 'P1_PAID')?.status;
  }).toBe('PAID');
  await page.getByTestId('tab-costs').click();
  await expect(page.getByText('PAID').first()).toBeVisible();

  await page.getByTestId('tab-inventory').click();
  await expect(page.getByTestId('handover')).toContainText('16 GPUs');
  await expect(page.getByTestId('drive-folders')).toBeVisible();
  await page.screenshot({ path: '/tmp/dep_flows.png', fullPage: true });
  // Deployments cannot be deleted: cancelling takes it off the availability list.
  await api.patch(`${BASE}/v1/deployments/${dep.id}`, { headers: auth, data: { cancelled: true } });
  await api.dispose();
});
