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
communications/inbound.py with sender-ownership re-checks. 10
approved Active (quality pending) Dec 22, 2026, plus
`family_join_request` below, which is **not yet submitted to Meta**:
create and approve it in the WhatsApp account before relying on the
WhatsApp buttons (cloud sends log as failed until then; the in-app
approve/decline card works regardless).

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

## family_join_request (Utility) - account/family update, PENDING Meta approval
"Namaste {{1}}, {{2}} signed up on Annalakshmi by Sewa Seattle and asked to join {{3}} for Sunday food service scheduling. Tap Approve to add them to your family, or Decline if this is not your family member. You can also decide in the app."
Buttons: Approve / Decline
Variables: {{1}} approver first name, {{2}} requester name, {{3}} family name
Sent only to adult members of the family being asked (never minors,
never opted-out numbers); the requester's phone is never included.
Button taps route as `family_join:approve|decline` and re-check that
the sender is an adult member of that family. On approval the
requester gets the existing `family_invite` template; a decline
sends no WhatsApp (the app shows it).

## party_join_decision (Utility) - request status update
"Namaste {{1}}, update on your Annalakshmi request: {{2}} for the cooking group on {{3}} at {{4}}. Details are available in the app. Reply here if you need help."
Variables: {{1}} first name, {{2}} accepted/declined wording, {{3}} date, {{4}} shelter

## service_completed (Utility) - service record update, no promotion
"Namaste {{1}}, your Annalakshmi Sunday service for {{2}} on {{3}} has been recorded as completed. Thank you. Reply here if any detail needs correction."
Variables: {{1}} first name, {{2}} shelter, {{3}} date

## Notes for submission
- Submit OTP first (authentication), then program_intro, sunday_cooking_slot,
  sunday_confirmed, reminders. Replacement/family/party/completed can
  follow; code template names must match env config.
- Sample values for Meta review: first name "Priya", shelter
  "Porchlight", date "Sunday, January 11".
- Do not add signup links, award levels, photos, or "share with
  friends" to these templates; that pushes them to Marketing.
- Sunday-slot/replacement messages go only to registered, opted-in
  volunteers; that existing relationship is the utility basis.
