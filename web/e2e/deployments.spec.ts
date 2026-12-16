import { test, expect } from '@playwright/test';
import { readFileSync } from 'node:fs';

// Supply Chain: deployments list, detail (checklist, costs) and legacy screens hidden.
const BASE = process.env.E2E_BASE_URL ?? 'https://dev.crm.tensorbay.io';
const tokens = JSON.parse(readFileSync('/tmp/e2e_tokens.json', 'utf8'));

test('deployments list, detail and nav', async ({ page }) => {
  await page.addInitScript((sess) => {
    localStorage.setItem('neocloud.session', JSON.stringify(sess));
  }, { accessToken: tokens.access, idToken: tokens.id, refreshToken: tokens.refresh, expiresAt: Date.now() + 3600_000 });
  await page.goto(`${BASE}/deployments`, { waitUntil: 'networkidle' });
  await expect(page.getByText('DEP-001').first()).toBeVisible();
  await expect(page.getByText('Brazil #1').first()).toBeVisible();
  await page.screenshot({ path: '/tmp/dep_list.png', fullPage: true });
  await page.getByText('DEP-001').first().click();
  await page.waitForLoadState('networkidle');
  await expect(page.getByText('Positivo').first()).toBeVisible();
  await expect(page.getByText('Bull').first()).toBeVisible();
  await page.screenshot({ path: '/tmp/dep_detail.png', fullPage: true });
  const nav = page.locator('nav');
  await expect(nav).not.toContainText('Reservations');
  await expect(nav).not.toContainText('Contracts');
});
