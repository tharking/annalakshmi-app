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
  // Sewa Feed timeline sits on Home below history; the shelter
  // list and recent service are gone from Home.
  await expect(page.getByRole('heading', { name: 'Sewa Feed' }))
    .toBeVisible();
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

// Every confirm dialog shares one host, so Sign out covers them all.
// A second seeded number keeps clear of the code resend cooldown.
test('confirm dialogs open, cancel and confirm', async ({ page }) => {
  await page.goto('/');
  await page.getByPlaceholder('Your mobile number').fill('5550100002');
  await page.getByLabel('Send WhatsApp code').click();
  await page.getByText('Verify and continue').click();
  await page.getByLabel('Profile', { exact: true }).last().click();

  const signOut = page.getByLabel('Sign out', { exact: true });
  await signOut.click();
  await expect(page.getByText('Sign out?')).toBeVisible();
  await page.getByLabel('Cancel', { exact: true }).last().click();
  await expect(page.getByText('Sign out?')).toHaveCount(0);

  await signOut.click();
  await expect(page.getByText('Sign out?')).toBeVisible();
  await signOut.last().click();
  await expect(page.getByPlaceholder('Your mobile number')).toBeVisible();
});
