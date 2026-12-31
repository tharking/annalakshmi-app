// Onboarding join-family batch: approved language, server-state
// wizard, confirmation before joining, deep-link separation, and
// reprompt/resume wiring must not regress.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';

const read = (path) => readFileSync(new URL(path, import.meta.url), 'utf8');
const wizard = read('../src/screens/OnboardingWizardScreens.tsx');
const auth = read('../src/context/AuthContext.tsx');
const nav = read('../src/navigation/index.tsx');
const client = read('../src/api/client.ts');
const invite = read('../src/utils/inviteLink.ts');
const home = read('../src/screens/HomeScreens.tsx');
const main = read('../src/screens/MainScreens.tsx');

// Approved language; never the rejected phrasing.
for (const expected of [
  'Join an existing family group',
  'Create a new family group',
  'Search for other families',
  'Continue and add my family members',
  'If you do not recognise these families',
  'Skip for now',
  'Waiting for an answer',
  'Is this you?',
  'Not now',
]) {
  assert.ok(wizard.includes(expected), `missing copy: ${expected}`);
}
assert.ok(!wizard.includes('I have an invite link'),
  'paste-invite action dropped; deep link only');
// Phase 1 number matching: server surfaces the invite after OTP,
// wizard explains it; no token/paste needed on the device.
assert.ok(wizard.includes("matched_by === 'number'"),
  'number-matched confirmation copy missing');
assert.ok(wizard.includes('We found an invite for your mobile number'),
  'number-matched explanation missing');
assert.ok(!wizard.includes('Start a family'),
  'rejected copy "Start a family" must not appear');

// Every contract endpoint is wired through the shared client.
for (const endpoint of [
  'onboarding/state/', 'onboarding/name/', 'onboarding/programs/',
  'onboarding/program/', 'onboarding/program/skip/',
  'onboarding/family-suggestions/', 'onboarding/family-search/',
  'onboarding/family/', 'onboarding/family/skip/',
  'onboarding/context/', 'onboarding/confirm/',
  'families/me/invites/', 'onboarding/invites/',
]) {
  assert.ok(client.includes(endpoint), `missing endpoint: ${endpoint}`);
}

// Confirmation before joining: OTP verify never carries the
// program slug; context is submitted, Confirm does the joining.
const signIn = auth.slice(auth.indexOf('const signInWithOtp'));
assert.ok(signIn.includes('api.verifyOtp(phone, code)'),
  'OTP verify must not pass program_slug');
assert.ok(!signIn.slice(0, 400).includes('pendingSignup.programSlug'),
  'OTP verify must not read the pending program');
assert.ok(wizard.includes('api.onboardingContext(body)'));
assert.ok(wizard.includes('api.onboardingConfirm('));
assert.ok(wizard.includes('Nothing joins until you confirm'));

// 409 create prompt and 400 program picker paths.
assert.ok(wizard.includes("'prompt_join_existing'"));
assert.ok(wizard.includes("'program_required'"));
assert.ok(wizard.includes('existing_family'));
assert.ok(wizard.includes('available_programs'));

// Deep links: family invite is distinct from Signup invite.
assert.ok(invite.includes("parts[at + 1] === 'family'"));
assert.ok(nav.includes("FamilyInviteLanding: 'invite/family/:token'"));
assert.ok(nav.includes('parseFamilyInviteToken'));
assert.ok(auth.includes('annalakshmi.pendingFamilyInvite'));

// Launch reprompt: state fetched in loadSession, blocking routes
// to the wizard, skipped setup resumes from Home and Profile.
assert.ok(auth.includes('api.onboardingState()'));
assert.ok(nav.includes('onboarding.blocking'));
assert.ok(nav.includes('onboardingWizardRequested'));
assert.ok(home.includes('<OnboardingResumeCard />'));
assert.ok(main.includes('<OnboardingResumeCard />'));
assert.ok(main.includes('<FamilyInviteShareCard />'));
assert.ok(wizard.includes('home_alert'));

// Privacy: other-family cards show adult bubbles only.
assert.ok(wizard.includes('adult_members'));
assert.ok(wizard.includes('never phone numbers or children'));

console.log('onboarding-join-family tests passed');

// Nakul screenshots: one logo, no developer strings, clear actions.
assert.ok(wizard.includes('const notices ='), 'notices-only header');
assert.ok(!wizard.includes('{family.match_reason}'),
  'raw match_reason code must not render');
assert.ok(wizard.includes("same_last_name: 'Shares your last name'"));
assert.ok(wizard.includes('humanLabel(signup.status)'),
  'raw signup status must not render');
assert.ok(!wizard.includes('expires in 7 days'),
  'family invite expiry is 1 year');

// Signed-out native links need the same HTTPS host as the build entitlements.
assert.ok(nav.includes('process.env.EXPO_PUBLIC_INVITE_HOST'));
assert.ok(nav.includes("'https://' + inviteHost"));
assert.ok(main.includes('  {estimateFields}'), 'organizer family signup estimates');

assert.ok(wizard.includes('setSuggestions(next.same_last_name_suggestions ?? [])'));
assert.ok(wizard.includes('No family groups matched your last name'));
assert.ok(wizard.includes('<FamilyInviteShareCard />'));

// All cooking paths must accept estimates on the relevant request.
const method = (start, end) => {
  const a = client.indexOf(start);
  const b = client.indexOf(end, a + start.length);
  assert.ok(a >= 0 && b > a);
  return client.slice(a, b);
};
assert.match(method('onboardingConfirm:', 'createFamilyInvite:'), /counts\?: SignupEstimates/);
assert.match(method('onboardingConfirm:', 'createFamilyInvite:'), /\.\.\.counts/);
assert.match(method('redeemInviteLink:', 'acceptOffer:'), /\.\.\.counts/);
assert.ok(wizard.includes('signup ? estimates.counts(chosenRole) : undefined'));
assert.ok(wizard.includes('<InviteInstallOptions saved />'));
const landing = read('../src/screens/InviteLinkScreens.tsx');
assert.ok(landing.includes('api.onboardingContext({ signup_invite_token: token, role })'));
assert.ok(landing.includes('api.redeemInviteLink(token, chosen, estimates.counts(chosen))'));
const install = read('../src/screens/InviteInstallOptions.tsx');
assert.ok(install.includes('Save invite and install the app'));
assert.doesNotMatch(install, /[?&]referrer=|signup_invite_token|family_invite_token/);
assert.match(method('applyForShift:', 'shiftInvites:'), /\.\.\.counts/);
assert.match(method('acceptOffer:', 'declineOffer:'), /\.\.\.counts/);
