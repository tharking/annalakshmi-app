# WhatsApp setup

WhatsApp is Annalakshmi's primary channel: sign-in codes (OTP), shift
offers with Yes/No + alternates, reminders, party updates, and
recognition. There is **no SMS fallback and no password login** — if
WhatsApp is down or misconfigured, volunteers cannot sign in, so treat
this setup as production-critical.

Local development needs none of this: `WHATSAPP_PROVIDER=console` prints
codes to backend logs. This guide is for staging and production.

**Supervisors normally do not follow the manual steps below.** With
one-tap Meta connect configured, a Program Supervisor connects their
program's WhatsApp account from Channel Settings in the app (Meta
Embedded Signup: log into Facebook, pick the WABA and number, tokens
stored encrypted server-side) — no system user, no permanent token to
generate or paste. See [meta-connect.md](meta-connect.md) for the
supervisor guide and the one-time operator setup. The manual path in
this guide remains the advanced fallback (and the env-fallback
account), and everything else here still applies either way:
business verification, approved templates **per WABA**, display-name
approval, webhook, messaging limits, and quality rating. Connecting
an account does not approve templates, verify the business, or enable
sending.

## How it fits together

```mermaid
flowchart LR
    APP["Mobile app"] -->|OTP request / API| API["Backend"]
    API -->|Send template message<br/>Graph API + access token| META["WhatsApp Cloud API"]
    META -->|Message| VOL["Volunteer's WhatsApp"]
    VOL -->|Yes / No / alternate reply| META
    META -->|Webhook POST<br/>signed with app secret| API
    API -->|Offer state updated| DB[("PostgreSQL")]
```

Which WhatsApp account/number is used is pure configuration — see
[configuration.md](configuration.md). Provider selection is by environment: `WHATSAPP_PROVIDER=console` locally,
`WHATSAPP_PROVIDER=cloud` in staging/production, with credentials from
env vars (see `.env.example`). CI always uses console/fakes and must
never message real numbers.

## Prerequisites

- A **Meta developer account** and a **Meta Business account** for the
  organisation (Sewa Seattle), with at least two admins.
- **Business verification** in Meta Business Manager — required to move
  beyond test numbers/limits and to raise messaging tiers. Start early;
  it can take days and needs legal-entity documents.
- A **dedicated phone number** for the WhatsApp Business account. It
  cannot be a number already registered on the WhatsApp consumer app
  (or must be migrated). Use an organisation-owned number, not a
  volunteer's personal number — volunteers will save it and reply to it.
- A public **HTTPS webhook URL** on the backend (staging/production)
  and a privacy policy URL for the Meta app review.
- Display name and profile for the number: Annalakshmi / Sewa Seattle
  branding, "Together We Serve Better", logo in deep purple/maroon/gold.

## Setup steps

1. **Create the Meta app** at developers.facebook.com → type
   "Business", add the **WhatsApp** product. Note the **App ID** and
   **App Secret** (`WHATSAPP_APP_SECRET`).
2. **Create / link the WhatsApp Business Account (WABA)** in the app's
   WhatsApp setup. Note the **WhatsApp Business Account ID**
   (`WHATSAPP_BUSINESS_ACCOUNT_ID`).
3. **Add the phone number** to the WABA and verify it (voice/SMS code to
   that number during setup is fine — that is Meta verifying the
   business number, unrelated to volunteer login). Note the **Phone
   Number ID** (`WHATSAPP_PHONE_NUMBER_ID`) — this is an ID, not the
   number itself.
4. **Create a system user** in Business Manager with access to the app
   and WABA, and generate a **permanent access token**
   (`WHATSAPP_ACCESS_TOKEN`) with `whatsapp_business_messaging` and
   `whatsapp_business_management` permissions. Do not use a personal
   user token — it expires and ties production to one person.
5. **Configure the webhook** in the app's WhatsApp settings:
   - Callback URL: `https://api.<domain>/api/v1/webhooks/whatsapp/`
     (implemented: GET handshake + signed POST; STOP/START/YES/
     MANUAL/LEAVE keywords and delivery statuses are processed,
     offer Yes/No replies are the next milestone).
   - Verify token: invent a random string, set it as
     `WHATSAPP_WEBHOOK_VERIFY_TOKEN` in the backend env, paste the same
     value into Meta. The backend answers Meta's `GET` handshake.
   - Subscribe to the `messages` field (inbound replies + delivery
     statuses).
   - The backend must verify the `X-Hub-Signature-256` header on every
     `POST` using the app secret, and reject unsigned requests.
6. **Set environment variables** in staging/production secret manager:
   `WHATSAPP_PROVIDER=cloud`, `WHATSAPP_ACCESS_TOKEN`,
   `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_BUSINESS_ACCOUNT_ID`,
   `WHATSAPP_WEBHOOK_VERIFY_TOKEN`, `WHATSAPP_APP_SECRET`,
   `WHATSAPP_API_VERSION` (pin a current Graph API version; upgrade
   deliberately before Meta deprecates it).
7. **Create and submit message templates** (next section) in WhatsApp
   Manager. Templates must be approved before use outside the 24-hour
   customer-service window.
8. **Test end-to-end on staging** with Meta's test number / allow-listed
   volunteer numbers: OTP login, offer Yes/No/alternate, reminder,
   opt-out. Then switch production to the real number.

## Message templates needed

Meta requires pre-approved templates for business-initiated messages
outside the 24-hour window after a user's last message. Categories
matter for pricing and approval: **authentication** (OTP), **utility**
(offers/reminders about an existing relationship), **marketing**
(recognition/signup promotion — use sparingly, higher scrutiny).

| Template | Category | Purpose | Key variables |
| --- | --- | --- | --- |
| `otp_login` | Authentication | Sign-in code | Code, expiry minutes |
| `shift_offer` | Utility | Offer a signup with Yes/No + alternates | First name, shelter, date, alternate dates |
| `shift_reminder_1mo` | Utility | ~1 month reminder | Shelter, date, menu/party details |
| `shift_reminder_1wk` | Utility | ~1 week reminder + confirm | Shelter, date, delivery notes |
| `replacement_needed` | Utility | Ask a nearby family to cover a dropout | Shelter, date |
| `party_join_decision` | Utility | Host accepted/declined a join request | Party date, host first name (address only after acceptance, in-app or 1:1 message) |
| `delivery_thank_you` | Utility | Thanks + recognition link after delivery | Shelter, recognition link |
| `recognition_post` | Marketing (if promotional) | Share recognition + signup link | Shelter, signup link |
| `program_intro` | Utility | Welcome on being added to the approved volunteers list: signup messages ahead, YES stay / MANUAL manual-only / LEAVE program opt-out / STOP (quick-reply buttons) | Program name |
| `volunteer_claimed` | Utility | Supervisor notice that a volunteer record was claimed (review flag when name mismatch + sensitive history) | Family, program |
| `family_join_request` | Utility | Ask an adult family member to approve/decline a join request (Approve/Decline quick replies; no requester phone) | Approver first name, requester name |

Template rules of thumb:

- Keep personal data minimal: first names, shelter, dates. Never DOB,
  social IDs, another family's phone/address.
- Buttons where possible: **Yes / No** quick replies on `shift_offer`,
  plus a way to choose an alternate (list/button or reply keyword).
  Button payloads must carry the offer ID so webhook handling is exact.
- Write templates in the voice of the programme ("Together We Serve
  Better"), in the languages volunteers use; each language version is
  approved separately.
- Template approval usually takes minutes to a day; rejected templates
  need edits and resubmission — do this well before launch, and never
  let a launch depend on an unapproved template.
- Track template names/versions in code config, not scattered strings,
  so a renamed template is a one-line change.

## Conversation rules and limits

- **24-hour window:** after a volunteer messages us, free-form replies
  are allowed for 24 hours; outside it, templates only. Design offer
  flows so the volunteer's Yes/No reply opens the window for follow-ups
  (party card, address after acceptance, delivery instructions).
- **Opt-in/opt-out:** volunteers opt in by signing up and verifying,
  or by supervisor attestation for existing volunteers (basis +
  attester recorded on upload; per-program strictness can require
  volunteer confirmation instead). Every added volunteer gets a
  welcome (approved list, signup messages, YES/MANUAL/LEAVE/STOP),
  staged in trial chunks (default 10, most recently active first,
  then pause: Continue is locked for a 24h observation window —
  0 disables, early override needs acknowledgement + reason,
  audit-logged — and each chunk is judged on its own metrics:
  any block/report, 2+ program opt-outs/STOPs, 3+ invalid numbers,
  or >25% program opt-out/STOP rate warns to clean the list or the
  account might get blocked; cumulative totals never clear a bad
  chunk, and the next chunk needs explicit supervisor
  confirmation past a warning). MANUAL = auto-scheduling opt-out only
  (manual shift picking + confirmations/reminders kept); LEAVE =
  program opt-out (membership inactive, no program messages);
  STOP = program opt-out + phone suppression. Honour all
  immediately and record them. (OTP for a login they initiate is
  still expected.) See [roles.md](roles.md) for the full model.
- **Messaging tiers/limits:** new numbers start with limited daily
  unique recipients; limits rise with quality rating and verification.
  Signup-offer bursts should be staggered, not blasted, to protect the
  quality rating.
- **Quality rating:** blocks/reports hurt the number. Only message
  opted-in volunteers, keep frequency sane (offers + 2 reminders +
  thank-you per service), and make declining effortless.
- **Costs:** Meta charges per conversation/template by category and
  country. Budget for OTP + utility templates per family per service;
  check current pricing — do not rely on figures in docs.

## Webhook handling requirements (backend)

- Verify signature, respond `200` fast, process asynchronously or
  idempotently — Meta retries, and duplicate Yes replies must not
  double-assign a shift.
- STOP/START/YES/MANUAL/LEAVE keywords are handled now
  (`handle_inbound_keyword`); mapping offer Yes/No replies to offer
  state transitions (`accept` / `decline` / `choose-alternate`) is
  the next milestone — note a bare YES currently means "stay" per
  the welcome message, so offer replies need button payloads with
  the offer ID to stay unambiguous.
- Delivery/read/failed statuses update staged-batch metrics
  (invalid numbers counted separately); blocks/reports are recorded
  when a provider signal exists.
- Log message IDs and statuses, never OTP codes; mask phone numbers in
  logs.

## Failure modes and fallbacks

- **Volunteer has no WhatsApp / lost number:** coordinator-assisted
  identity re-verification and number change. No SMS/password backdoor.
- **Meta outage or template rejection:** offers/reminders pause; the
  app still shows offer state, and coordinators can phone families for
  imminent Signups. Monitor Meta status + webhook failures (see
  [deployment.md](deployment.md#backups-monitoring-and-incident-basics)).
- **Number banned/quality collapse:** prevention is opt-in discipline
  above; recovery is via Meta Business support with the organisation
  account — another reason accounts must be organisation-owned.


## Per-program WhatsApp accounts

Each program has its own WhatsApp Business account/number, connected
by its Program Supervisor in the app (Profile → WhatsApp/Facebook/
Instagram settings) via one-tap Meta connect
([meta-connect.md](meta-connect.md)), or entered manually as the
advanced fallback: phone-number ID, WABA ID, display number,
template names, and the access token (Fernet-encrypted at rest,
write-only in the API, never returned). Sends resolve program config first, then the
deployment env account, then console. Signup-link OTP uses that
program's account; returning-user login uses the env/default account
(no program context yet). Each program's templates must be approved
in its own WABA, including the `program_intro` welcome template
with YES/MANUAL/LEAVE quick-reply buttons. Inbound webhook routing
per program is by phone-number ID, verified with that program's
app secret / verify token from channel config (env fallback).
Per-program trial chunk size, observation window hours, per-chunk
warning thresholds (block/report, opt-out/STOP and invalid counts,
plus the legacy opt-out percent), and opt-in strictness are
supervisor-editable channel settings.

## Token rotation

Meta's system-user UI does not list tokens by date or label: revoking
revokes **all** tokens for that system user, including the one in use.
Rotate in one sitting: revoke all, generate a new permanent token
(expiry Never, only `whatsapp_business_management` +
`whatsapp_business_messaging`), paste it into Railway
`WHATSAPP_ACCESS_TOKEN` (backend service), deploy, then verify the
sender still shows Connected in WhatsApp Manager and a test send works.
Never paste token values into chat, issues, or docs.

Last rotation: Dec 26, 2026. All prior tokens revoked; replacement
permanent token deployed to Railway staging (backend online), sender
Connected, and `family_join_request` approved Active. Caveat: an
extra token generated during that rotation remains valid until the
next revoke-all rotation; fold its removal into that rotation.
