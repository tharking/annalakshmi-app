# WhatsApp templates: utility-first wording

Design rule (Kamal, Dec 21, 2026): templates should read as customer
service / utility updates about an existing volunteer account or a
scheduled Sunday service, never as marketing promotion. No signup
links, awards, recognition, "join now", offers, discounts, or
promotional calls to action in utility templates. Recognition posts
stay on Facebook/Instagram/WhatsApp groups, not business templates.

Categories: OTP is Authentication. Everything else below is Utility,
tied to a registered volunteer, an assigned/pending Sunday, or an
account change. Meta makes the final category call on review; wording
below avoids promotional signals so utility classification is likely.

Language en_US. Variables are positional {{1}}, {{2}}, ...; the
provider passes them as body parameters and quick-reply payloads
(annalakshmi:v1:<kind>:<action>:<reference_id>) centrally in
communications/providers.py TEMPLATE_SPECS; button taps route in
communications/inbound.py with sender-ownership re-checks. 11
approved Active (quality pending): 10 on Dec 22, 2026, plus
`family_join_request` approved Dec 26, 2026 (wording below).
Approved template bodies are Meta-locked: do not edit a body here or
in code without resubmitting the template for Meta review. This
includes "Annalakshmi scheduling" and Sunday wording in approved
bodies, which stay as documented exceptions.

## annalakshmi_otp (Authentication)
Meta authentication template format, copy-code button.
Body: "{{1}} is your Annalakshmi verification code. It expires in 10 minutes. Do not share this code."
Footer: "Annalakshmi by Sewa Seattle"

## program_intro (Utility) - account update
"Namaste {{1}}, this is Annalakshmi by Sewa Seattle. Your number is on our volunteer list for Sunday food service scheduling. You may receive messages about available Sundays, confirmations, and reminders. Reply YES to stay on the scheduling list, MANUAL to choose Sundays yourself, LEAVE to leave the program, or STOP to stop all messages."
Buttons: Yes, stay / Manual only / Leave
Variables: {{1}} first name

## sunday_cooking_slot (Utility) - scheduling update to registered volunteer
"Namaste {{1}}, this is Annalakshmi scheduling. A Sunday cooking slot is available at {{2}} on {{3}}. Please reply YES if your family can cook and deliver, or NO if not available. If you reply NO, we can share other available Sundays."
Buttons: Yes, we can serve / Not available
Variables: {{1}} first name, {{2}} shelter, {{3}} date

## signup_invite (submitted Dec 28, 2026; Utility appeal pending)
"Namaste {{1}}, this is a scheduled service update from Annalakshmi. Annalakshmi is looking for volunteers to prepare {{2}} meals to serve {{3}} on {{4}}. Account service record: {{5}} Please check your availability for this scheduled service and confirm your response as host, contributor, or delivery in the app. Thank you."
Button: Open Annalakshmi (static URL; no payload component)
Variables: {{1}} first name, {{2}} meals, {{3}} shelter(s), {{4}} date, {{5}} elapsed-service phrase
{{5}} is computed from the family's last verified program service: days since last service, plus whole months once at least 30 days have passed, capped as "12+ months" (for example, "You have not volunteered in 6 months, which is 182 days since your last service."). When no service history is available, {{5}} is the neutral required value "No recent service is recorded on your account."
Meta recategorized the submitted template to Marketing; a Utility review/appeal is pending. Do not configure the template name until Meta approves it as Utility. Code path is live behind config: set `WHATSAPP_SIGNUP_INVITE_TEMPLATE=signup_invite` (or the per-program template name) only after that approval. Until then invites fall back to `sunday_cooking_slot` + in-app inbox/push/Home, while the inbox keeps Accept / Other date / Skip actions.

## sunday_confirmed (Utility) - confirmation
"Namaste {{1}}, your Annalakshmi Sunday service is confirmed for {{2}} on {{3}}. We will send a reminder one month before and one week before. Reply here if your plans change."
Variables: {{1}} first name, {{2}} shelter, {{3}} date

## reminder_1month (Utility)
"Namaste {{1}}, reminder from Annalakshmi: your family is scheduled for Sunday food service at {{2}} on {{3}}. Please reply CONFIRM if you are still available, or CHANGE if you need a substitute."
Buttons: Confirm / Need a substitute
Variables: {{1}} first name, {{2}} shelter, {{3}} date

## reminder_1week (Utility)
"Namaste {{1}}, reminder from Annalakshmi: your family is scheduled this Sunday, {{3}}, for food service at {{2}}. Please reply CONFIRM if you are still available, or CHANGE if you need a substitute."
Buttons: Confirm / Need a substitute
Variables: {{1}} first name, {{2}} shelter, {{3}} date

## replacement_needed (Utility) - service coverage update
"Namaste {{1}}, this is Annalakshmi scheduling. Coverage is needed for Sunday food service at {{2}} on {{3}} because the scheduled family is unavailable. Please reply YES if your family can cover, or NO if not available."
Buttons: Yes, we can cover / Not available
Variables: {{1}} first name, {{2}} shelter, {{3}} date

## family_invite (Utility) - account/family update
"Namaste {{1}}, {{2}} added you to their family on Annalakshmi by Sewa Seattle for Sunday food service scheduling. Reply YES to confirm this is your number, or STOP if this was not expected."
Buttons: Yes, confirm / Stop
Variables: {{1}} first name, {{2}} inviter name

## family_join_request (Utility) - account/family update, approved Dec 26, 2026
"Hello {{1}}, {{2}} has asked to join your family in Annalakshmi. Approve only if you know them."
Buttons: Approve / Decline
Variables: {{1}} approver first name, {{2}} requester name
Sent only to adult members of the family being asked (never minors;
WhatsApp-off numbers get inbox+push only); the requester's phone is
never included. Button taps route as `family_join:approve|decline`
and re-check that the sender is an adult member of that family. The
requester is told either way via `family_join_decision` below.

## service_completed (Utility) - service record update, no promotion
"Namaste {{1}}, your Annalakshmi Sunday service for {{2}} on {{3}} has been recorded as completed. Thank you. Reply here if any detail needs correction."
Variables: {{1}} first name, {{2}} shelter, {{3}} date

## Config-gated generic templates (submitted Dec 28, 2026)

These five replace borrowing unrelated approved templates (a
cancellation must never ride `sunday_confirmed`, a pics chase must
never ride `service_completed`). Each is blank by default in env
(`WHATSAPP_<KIND>_TEMPLATE=`) and per-program config: blank means
inbox+push only, no WhatsApp. Set a name only after Meta approves
that exact body as Utility. `signup_update` and
`signup_pics_needed` remained Utility in review; Meta recategorized
`organizer_alert`, `account_update`, and `family_join_decision` to
Marketing and Utility appeals are pending. Sample values: first
name "Priya", shelter "Porchlight", date "Sunday, January 11".

### signup_update (Utility) - Signup status update
"Namaste {{1}}, update on your Annalakshmi Signup for {{2}} on {{3}}: {{4}} Open the app for details. Reply here if you need help."
Variables: {{1}} first name, {{2}} shelter(s), {{3}} date, {{4}} update summary (one line, no links)
Used for: assignment removed/unassigned, grouped/unlinked changes,
host cancel, shelter closure, offer withdrawn, application not
placed / slot filled, replacement claimed/declined/cancelled,
menu/supply/delivery/photo updates to the
team, invite expired, accept-failed replies.

### organizer_alert (Utility appeal pending) - organizer account update
"Namaste {{1}}, this is a scheduled service update from Annalakshmi for your organizer account. Recorded change: {{2}} Please review the updated service record in the Annalakshmi app. Thank you."
Variables: {{1}} first name, {{2}} summary (one line, no links)
Used for: new Signup confirmed, invite accepted/declined/skipped/
other-date/expired, substitute requested, unlinked shelter needs a
family, volunteer record claimed, delivery completed/cancelled,
pictures uploaded, host submitted (ready for post), ready without
pictures, application withdrawn, replacement cancelled, invite-link
redeemed.

### account_update (Utility appeal pending) - account change update
"Namaste {{1}}, this is an account update from Annalakshmi. Recorded change to your account: {{2}} Please review your account record in the Annalakshmi app. Thank you."
Variables: {{1}} first name, {{2}} summary (one line, no links)
Used for: phone number changed (both numbers), family-join request
withdrawn/expired notice to approvers.

### family_join_decision (Utility appeal pending) - family request status
"Namaste {{1}}, this is an account update from Annalakshmi about your family record for {{2}}. Recorded decision: {{3}} Please review your account record in the Annalakshmi app. Thank you."
Variables: {{1}} first name, {{2}} family name, {{3}} decision wording ("approved your request to join their family." / "could not add you to their family at this time.")
Sent to the requester on approve AND decline (never to a marked
minor).

### signup_pics_needed (Utility) - pictures/details chase
"Namaste {{1}}, thank you for serving with Annalakshmi at {{2}} on {{3}}. Please open the app to add your pictures and Signup details for the thank-you post. Reply here if you need help."
Variables: {{1}} first name, {{2}} shelter(s), {{3}} date
Used after delivery completes and for the organizer pics nudge.

## Notes for submission
- Submit OTP first (authentication), then program_intro, sunday_cooking_slot,
  sunday_confirmed, reminders. Replacement/family/party/completed can
  follow; code template names must match env config.
- Submitted Dec 28, 2026: `signup_invite`, `signup_update`,
  `organizer_alert`, `account_update`, `family_join_decision`,
  `signup_pics_needed`. Until each is approved as Utility its
  env/per-program name stays blank and that kind is inbox+push
  only (signup_invite falls back to `sunday_cooking_slot`).
- Sample values for Meta review: first name "Priya", shelter
  "Porchlight", date "Sunday, January 11".
- Do not add signup links, award levels, photos, or "share with
  friends" to these templates; that pushes them to Marketing.
- Sunday-slot/replacement messages go only to registered, opted-in
  volunteers; that existing relationship is the utility basis.

## Link targets: detail first, action on top (Kamal, Jan 1 2027)

Every in-app and push/inbox link naming a Signup lands on the
Signup detail page; a link naming an action (host/menu/shelter/
delivery/pics/thank-you/complete/invite) lands on the detail
with that action page open on top, so Back/Complete returns to
the detail, never to a listing. Inbox/push carry this as
`deep_link {route: signup_detail, params: {shift_id, section}}`
(backend `app_notifications.signup_deep_link`, section derived
from the notice kind/reference; plain action words normalize
via the same alias table on backend and mobile). Web/native
URLs use `/signup-detail/<id>?section=<section>` (or
`/<section>` suffix); the legacy `/thank-you-post/<id>` action
link resolves to detail + `section=post`. Generic invite links
(`/invite/<token>`) stay the join landing; after joining, "View
this Signup" opens the detail, and alternate dates open detail
+ `section=invites`.

WhatsApp templates cannot carry that per-Signup target today:
approved bodies are Meta-locked, body variables strip URLs
(`template_param_text`), quick-reply buttons echo only the
`annalakshmi:v1:<kind>:<action>:<reference_id>` payload back to
the webhook (no app navigation), and the one URL button
(`signup_invite` "Open Annalakshmi") is a static URL baked into
the template with no variable suffix. So a WhatsApp tap opens
the app (or answers in WhatsApp) and the mirrored inbox/push
row for the same notice carries the exact detail+section link.
To make a WhatsApp button land directly on detail+section, a
new template version must be submitted with a dynamic URL
button whose variable suffix is
`signup-detail/<shift_id>?section=<section>`; the landing
already resolves that section param (aliases included), and
the provider would send the suffix as the button's `url`
parameter. Do not put the URL in a body variable instead.
