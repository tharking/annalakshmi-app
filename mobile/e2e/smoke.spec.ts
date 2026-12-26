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
  await page.getByText('Verify and continue').click();

  await expect(page.getByText('Organizer home')).toBeVisible({
    timeout: 30_000,
  });
  await page.getByLabel('Signups', { exact: true }).last().click();
  await expect(page.getByText('Signups').first()).toBeVisible();
});
