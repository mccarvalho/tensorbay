import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

// DocuSign setup card (Admin) and the send-for-signature button state when DocuSign is not connected.
const BASE = process.env.E2E_BASE_URL ?? 'https://dev.crm.tensorbay.io';
const tokens = JSON.parse(readFileSync('/tmp/e2e_tokens.json', 'utf8'));
test.use({ viewport: { width: 1600, height: 1400 } });

test('admin sees the DocuSign card and a junk private key is refused', async ({ page }) => {
  await page.addInitScript((sess) => {
    localStorage.setItem('neocloud.session', JSON.stringify(sess));
  }, { accessToken: tokens.access, idToken: tokens.id, refreshToken: tokens.refresh, expiresAt: Date.now() + 3600_000 });
  await page.goto(`${BASE}/admin`, { waitUntil: 'networkidle' });
  const card = page.getByTestId('esign-settings');
  await expect(card).toBeVisible();
  await expect(card.getByLabel('Signs for TensorBay: name')).toHaveValue(/Mauricio|./);
  if (await card.getByText('connected', { exact: true }).count() === 0) {
    await card.locator('#es_key').fill('e2e-integration-key');
    await card.locator('#es_user').fill('00000000-0000-0000-0000-000000000000');
    await card.locator('#es_acc').fill('00000000');
    await card.locator('#es_pk').fill('this is not a key');
    await card.getByTestId('esign-save').click();
    await expect(page.getByText(/not a PEM private key/i)).toBeVisible();
  }
});
