import { expect, test } from '@playwright/test';

// Fictional seed only. The 555 test organizer code is prefilled by
// the local backend; no WhatsApp is sent.
test('sign-in, Home and Signups render', async ({ page }) => {
  await page.goto('/');
  await expect(page.getByPlaceholder('Your mobile number')).toBeVisible();
  await expect(
    page.getByText("We'll send a WhatsApp code to this number."),
  ).toBeVisible();

  await page.getByPlaceholder('Your mobile number').fill('5555555555');
  await page.getByLabel('Send WhatsApp code').click();

  await expect(page.getByText('Enter your code')).toBeVisible();
  await expect(page.getByLabel('Use a different number')).toBeVisible();
  await page.getByLabel('Resend code', { exact: true }).click();
  await expect(page.getByText(/Resend code in [0-9]+s/)).toBeVisible();
  await page.getByText('Verify and continue').click();

  await expect(page.getByText('Organizer home')).toBeVisible({
    timeout: 30_000,
  });
  // Sewa Feed timeline sits on Home below history; the shelter
  // list and recent service are gone from Home.
  await expect(page.getByText('Sewa Feed')).toBeVisible();
  await expect(page.getByText('Recent service')).toHaveCount(0);
  // Manage Shelters row lands on shelter issues.
  await page.getByLabel('Manage', { exact: true }).last().click();
  await page.getByLabel(/Shelters\. Needs attention/).click();
  await expect(page.getByText(
    'What needs attention, what is on track, and closed shelters.',
  )).toBeVisible();
  await page.getByLabel('Go back').click();
  await page.getByLabel('Signups', { exact: true }).last().click();
  await expect(page.getByText('Signups').first()).toBeVisible();
});

test('new volunteer confirms a surname and can invite family when unmatched', async ({ page }, info) => {
  await page.goto('/');
  await page.getByPlaceholder('Your mobile number').fill(info.retry ? '4255550197' : '4255550196');
  await page.getByLabel('Send WhatsApp code').click();
  await page.getByText('Verify and continue').click();
  const first = page.getByLabel('First name (required)', { exact: true });
  const last = page.getByLabel('Last name (required)', { exact: true });
  await expect(first).toBeVisible({ timeout: 30_000 });
  await first.fill('Asha');
  await last.fill('Alderwood');
  await page.getByRole('button', { name: 'Continue', exact: true }).click();
  await expect(page.getByText(/No family groups matched/)).toBeVisible({ timeout: 20_000 });
  await expect(page.getByText('Create and share invite link')).toBeVisible();
  await page.getByText('Search for other families').click();
  await expect(page.getByText('Join an existing family group')).toBeVisible();
});

test('sign-in help and keyboard navigation on a narrow screen', async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 640 });
  await page.goto('/');
  const privacy = page.getByRole('link', { name: 'How we use your number' });
  await expect(privacy).toBeVisible();
  await expect(page.getByText(/No WhatsApp/)).toBeVisible();
  await expect(page.getByText(/Sign in or create an account/)).toBeVisible();
  const phone = page.getByPlaceholder('Your mobile number');
  await phone.focus();
  await page.keyboard.press('Tab');
  await expect(page.getByLabel('Send WhatsApp code')).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
});
