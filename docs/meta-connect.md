# Meta connect: one-tap WhatsApp and Facebook/Instagram

Program Supervisors can connect their program's WhatsApp Business
account, Facebook Page, and linked Instagram account from Channel
Settings in the mobile app: tap **Connect**, log into Facebook, pick
the account to use, and the backend stores the resulting tokens
encrypted, per program, server-side. Tokens are never shown in the
app or returned by the API.

This replaces the old manual path (create a system user, generate a
permanent token, paste IDs and tokens into the app) for most
supervisors. Manual token paste remains available as an advanced
fallback — for example when one-tap connect is not configured on
this deployment, or when an operator has already provisioned tokens
by hand. See [whatsapp-setup.md](whatsapp-setup.md) for the manual
WhatsApp path and [configuration.md](configuration.md) for where
every value lives.

Two things connecting does **not** do:

- **It does not enable the channel.** A freshly connected WhatsApp
  account, Page, or Instagram account stays off until the supervisor
  turns the channel on in Channel Settings.
- **It does not enable live posting or sending.** The existing
  dry-run / triple-safety rules are unchanged: channel enabled,
  posting mode set to live, and the program's account ID + token
  present. Connected-but-off and connected-but-dry-run send and post
  nothing to real people; dry-run only logs what would have gone out.

If the deployment operator has not configured Meta connect (see
[Operator setup](#operator-setup-one-time-per-deployment)), tapping
Connect shows a note that one-tap connect is unavailable on this
deployment and points at the manual fallback. Nothing breaks; the
rest of Channel Settings works as before.

---

## Supervisor guide

You need to be a **Program Supervisor** for the program (see
[roles.md](roles.md)). Coordinators and volunteers cannot connect or
disconnect channels.

Before you start, make sure you can log into the Facebook account
that has admin access to the assets you want to connect:

- **WhatsApp:** admin access to the Meta Business account that owns
  (or will own) the WhatsApp Business Account (WABA) and its phone
  number.
- **Facebook Page:** admin (full control) access to the Page.
- **Instagram:** the Instagram account must be a professional
  (Business or Creator) account linked to that Facebook Page.

Use an organisation-owned Facebook/Business account where possible,
not a volunteer's personal account — if that person leaves, the
program can lose access to its own channels. Keep at least two
admins on the Business account.

### Connect WhatsApp

1. In the mobile app, open **Profile → WhatsApp/Facebook/Instagram
   settings** (Channel Settings) for your program.
2. Under WhatsApp, tap **Connect WhatsApp**.
3. A Facebook login opens (Meta's Embedded Signup flow). Log into
   the Facebook account that administers your organisation's Meta
   Business account. If you are already logged in as the wrong
   person, switch accounts here — see Troubleshooting.
4. Follow Meta's prompts: choose (or create) the **Meta Business
   account**, then choose (or create) the **WhatsApp Business
   Account (WABA)**, then choose (or add and verify) the **phone
   number** the program will send from.
   - The number must be a dedicated business number. A number
     already registered on the WhatsApp consumer app, or already
     registered to a different WABA/provider, cannot simply be
     added — see Troubleshooting.
   - Meta may ask you to verify the number with a voice/SMS code
     during setup. That is Meta verifying the business number; it is
     unrelated to volunteer login codes.
   - Set the display name volunteers will see (program/organisation
     name). Meta reviews display names; an unapproved name can limit
     sending until it is fixed.
5. Review the permissions Meta lists and confirm. You are granting
   this app access to manage that WABA and send messages from that
   number — nothing about your personal profile or friends.
6. You return to the app. If more than one WABA/number is available
   to pick from, the app asks you to **select** the one for this
   program. Pick carefully: this program's OTP codes, shift offers,
   and reminders will come from that number.
7. Channel Settings now shows WhatsApp as **connected** with the
   WABA and display number. It is still **off** (and dry-run) until
   you enable it — see
   [Connected, but off / dry-run](#connected-but-off--dry-run).

Connecting does not create or approve message templates. Templates
must still exist and be approved **in that WABA** before
business-initiated messages can be sent outside the 24-hour window
(see [whatsapp-setup.md](whatsapp-setup.md#message-templates-needed)).
A WABA connected from another tool does not bring templates approved
in a different WABA with it.

### Connect Facebook Page and Instagram

1. In Channel Settings, under Facebook/Instagram, tap **Connect
   Facebook Page** (wording may vary slightly).
2. Log into Facebook with the account that has admin access to the
   Page (Meta's Facebook Login for Business flow).
3. Choose the **Meta Business account** and the **Facebook Page**
   for this program. If you administer several Pages, pick the
   program's Page, not a personal or unrelated Page.
4. If that Page has a linked professional Instagram account, it is
   offered as part of the same connection; select/confirm it if the
   program should also post to Instagram. If no Instagram account is
   offered, the account is probably not professional or not linked
   to the Page — see Troubleshooting.
5. Review the permissions and confirm. You are granting this app
   access to read the Page list, read Page engagement, publish posts
   to that Page, and (for Instagram) read the account and publish
   content to it.
6. Back in the app, select the Page (and Instagram account, if
   offered) if asked to choose between several.
7. Channel Settings shows the Page (and Instagram account) as
   **connected**, still **off** / dry-run until you enable posting.

### Picking assets: one program, one set of accounts

- Each program connects its **own** WABA/number, Page, and Instagram
  account. Connecting an account to one program does not connect it
  to any other program, even in the same city.
- Do not connect the same WhatsApp number to two programs expecting
  both to send from it as if independent: replies, templates,
  quality rating, and messaging limits all belong to that one
  WABA/number, and inbound routing is by phone-number ID. If two
  programs genuinely share an organisation number, talk to the
  deployment operator first.
- If you pick the wrong asset, disconnect (below) and connect again,
  choosing the right one. Reconnecting replaces the stored
  connection for that channel; it does not delete anything in Meta.

### Connected, but off / dry-run

"Connected" only means the backend holds valid tokens and IDs for
the account you picked. Nothing is sent or posted until you also:

1. Turn the channel **on** in Channel Settings, and
2. For Facebook/Instagram posting, set posting mode to **live**
   (dry-run only logs what would post). The deployment-wide env
   fallback keeps the same triple safety; see
   [configuration.md](configuration.md#social-posting-safety).

Recommended order for a new connection:

1. Connect, and confirm the WABA/number or Page/handle shown is the
   right one.
2. Use the **test buttons** (below) while still off/dry-run.
3. For WhatsApp, confirm the needed templates are approved in that
   WABA and the display name is approved.
4. Enable the channel, still in dry-run where that applies, and
   check logs/drafts look right.
5. Only then switch to live, ideally before a quiet service week,
   not the morning offers go out.

### Test buttons

Channel Settings has test actions for WhatsApp, Facebook, and
Instagram:

- **Test WhatsApp** sends only to your own (the supervisor's) phone.
  In dry-run/console mode it simulates and sends nothing.
- **Test Facebook / Test Instagram** simulate in dry-run. A live
  test creates a real public post, so the app asks you to confirm
  first — only confirm if you are happy for that post to be public,
  and delete it afterwards if it was only a test. Instagram tests
  also need a photo, as Instagram posts always do.

A successful test proves the stored token and IDs work. It does not
prove templates are approved, the display name is approved, or
messaging limits are high enough for a full Signup offer burst —
check those in Meta's WhatsApp Manager / Business settings.

### Disconnect / revoke

1. In Channel Settings, tap **Disconnect** for the channel and
   confirm.
2. The backend removes the stored connection (tokens and IDs) for
   that program and channel. The channel can no longer send/post
   through that connection; if it was enabled, treat it as off until
   reconnected or manually configured.
3. Disconnecting here does **not** delete the WABA, phone number,
   Page, Instagram account, templates, or message history in Meta,
   and it does not change opt-ins/opt-outs already recorded in the
   app.
4. To also revoke this app's access on Meta's side, remove the app
   in Facebook/Meta Business Settings (Business integrations / app
   access for that Business account — labels vary). Do this when a
   program leaves the deployment, an admin leaves, or you suspect a
   token was exposed. After a Meta-side revoke, reconnecting in the
   app requires going through Connect again and re-granting access.

If you only need to fix a wrong pick, disconnect + reconnect in the
app is enough; a Meta-side revoke is the stronger, organisation-level
step.

### Troubleshooting

**It logged me in as the wrong Facebook account.**
The login uses whichever Facebook account the browser/app session
holds. Log out of Facebook (or use the account switcher in Meta's
login prompt), then tap Connect again and log in as the account
that administers the organisation's Business account/Page. Connecting
with a personal account that has no access to the assets will show
an empty or wrong list of Businesses/Pages/WABAs.

**No Page to pick / "you don't have access".**
You need admin (full control) access to the Page, ideally through
the Meta Business account that owns it — Page roles granted only in
the old Page settings may not be enough for Facebook Login for
Business. Ask a Business admin to grant you access in Business
Settings, then reconnect. Also check you picked the right Business
account in the flow; Pages under a different Business will not be
offered.

**Instagram account is not offered.**
Instagram posting requires a professional (Business or Creator)
Instagram account **linked to the Facebook Page** you selected.
Personal accounts cannot be connected for publishing. In Instagram
settings, switch to a professional account, then link it to the Page
(Page settings / Meta Business Suite → Instagram accounts), and run
Connect again. Also confirm you selected the Page it is linked to,
not another Page.

**Phone number already registered elsewhere.**
A number can be registered to only one WhatsApp account at a time.
Common cases: it is still on the WhatsApp consumer app (delete that
WhatsApp account or use a different number — migrating loses consumer
chats), it is on another WABA, or it is with another provider/BSP.
The previous registration must be released/migrated first, which can
need the current provider's or Meta support's help and can take time.
Prefer a fresh organisation-owned number for a new program; it avoids
migration delays and keeps the program's identity separate from
anyone's personal number.

**Connected, but messages fail / templates missing.**
Templates are approved **per WABA**. Check WhatsApp Manager for the
connected WABA: every template the program uses (OTP, offer,
reminders, `program_intro`, etc.) must exist there with the exact
name/language configured in Channel Settings, and be approved.
Also check the display name is approved, the number's quality rating
and messaging limit (new numbers start with a low daily unique-
recipient limit that rises with quality and business verification),
and that the channel is actually enabled (connected-but-off sends
nothing by design).

**Connect says one-tap connect is not available.**
The deployment operator has not configured Meta connect yet (the
backend returns `503 meta_connect_not_configured`). Use the manual
advanced fallback in Channel Settings, or ask the operator to finish
[Operator setup](#operator-setup-one-time-per-deployment). This is a
deployment setting, not something wrong with your Facebook account.

**The flow expired or was cancelled.**
Login/selection sessions are short-lived. If you leave Meta's flow
half-finished, get an expired-session error, or cancel, nothing is
connected and nothing is half-saved: just tap Connect and start
again.

**Connected the wrong WABA/Page.**
Disconnect that channel in Channel Settings, then Connect again and
pick the right asset. Check the display number / Page name shown
afterwards before enabling anything.

---

## Operator setup (one-time, per deployment)

One Meta app serves the whole deployment; each program's supervisor
then connects their own accounts through it. Console labels in Meta
for Developers / Business Settings change often — treat the names
below as the concepts to look for, and verify against Meta's current
documentation when a label does not match.

### 1. Create the Meta app

1. At developers.facebook.com, create an app of type **Business**,
   owned by the organisation's Meta Business account (not a personal
   account). Keep at least two admins.
2. Note the **App ID** and **App Secret** (App settings → Basic).
   These become `META_APP_ID` and `META_APP_SECRET`.
3. In App settings → Basic, set:
   - **App domains:** the backend's public domain.
   - **Privacy Policy URL:** a public HTTPS page describing what the
     app does with Meta data. Meta requires this for login/review;
     see [privacy.md](privacy.md) for what the policy must cover.
   - Terms of Service URL and app icon/category as the console
     requires for the products you add.
4. Add the products:
   - **WhatsApp** (WhatsApp Business Platform), and
   - **Facebook Login for Business**.

### 2. WhatsApp Embedded Signup configuration

1. In the app's WhatsApp product settings, create an **Embedded
   Signup configuration** (sometimes under WhatsApp → Embedded
   Signup / Configurations). Note its **configuration ID** →
   `META_EMBEDDED_SIGNUP_CONFIG_ID`.
2. The configuration should request the WhatsApp permissions below
   and let the supervisor create/select a Business account, WABA,
   and phone number.
3. Register the **redirect URI** (step 4) anywhere the console asks
   for valid OAuth redirect URIs for this configuration.

### 3. Facebook Login for Business configuration

1. In the Facebook Login for Business product, create a **login
   configuration** for Page/Instagram connection. Note its
   **configuration ID** → `META_FACEBOOK_LOGIN_CONFIG_ID`.
2. The configuration should request the Page/Instagram permissions
   below and let the supervisor select a Business account and Page
   (with its linked Instagram account).
3. Register the same **redirect URI** (step 4) as a valid OAuth
   redirect URI for this configuration/login product.

### Permissions requested

| Permission | Used for |
| --- | --- |
| `whatsapp_business_management` | Read/manage the WABA and phone numbers the supervisor picks |
| `whatsapp_business_messaging` | Send WhatsApp messages from the connected number |
| `pages_show_list` | List Pages the supervisor can choose from |
| `pages_read_engagement` | Read Page details/engagement needed to identify and verify the Page |
| `pages_manage_posts` | Publish recognition posts to the connected Page |
| `instagram_basic` | Read the linked Instagram professional account's basic details |
| `instagram_content_publish` | Publish recognition posts to that Instagram account |
| `business_management` | Read Business account assets so supervisors can pick the right Business/Page/WABA |

Request only what the flow uses. Extra permissions slow App Review
and give supervisors a scarier consent screen.

### 4. Redirect URI, domains, and return URL

- **Redirect URI:** `META_CONNECT_REDIRECT_URI`, defaulting to
  `PUBLIC_BASE_URL` + `/api/v1/meta/connect/callback/`. Register
  this exact URI (scheme, host, path, trailing slash) in the Meta
  console for both configurations. A mismatch is the most common
  cause of "URL blocked / redirect_uri_mismatch" errors. It must be
  public HTTPS in staging/production.
- **App domains:** the same public domain, in App settings → Basic.
- **App return URL:** `META_CONNECT_APP_RETURN_URL`, default
  `annalakshmi://meta-connect` — the mobile deep link the callback
  sends the supervisor back to. Change it only if the mobile scheme
  (`EXPO_SCHEME`) changes; keep the two in sync.

### 5. Webhook

Inbound WhatsApp messages and delivery statuses still arrive on the
existing webhook; Embedded Signup does not replace it:

- Callback URL: `https://api.<domain>/api/v1/webhooks/whatsapp/`
- Verify token: `WHATSAPP_WEBHOOK_VERIFY_TOKEN` in backend env, same
  value pasted into Meta.
- Subscribe to the `messages` field.
- The backend verifies `X-Hub-Signature-256` with the app secret
  (`META_APP_SECRET`, falling back to `WHATSAPP_APP_SECRET`) and
  routes per program by phone-number ID.

See [whatsapp-setup.md](whatsapp-setup.md) for the full webhook and
template requirements.

### 6. Environment variables

Set in the host secret manager (see
[configuration.md](configuration.md) for the full matrix):

| Variable | Required | Notes |
| --- | --- | --- |
| `META_APP_ID` | Yes, for connect | The Meta app's ID |
| `META_APP_SECRET` | Yes, for connect | Falls back to `WHATSAPP_APP_SECRET` when unset; set explicitly if they ever differ |
| `META_EMBEDDED_SIGNUP_CONFIG_ID` | Yes, for WhatsApp connect | Embedded Signup configuration ID |
| `META_FACEBOOK_LOGIN_CONFIG_ID` | Yes, for Page/IG connect | Facebook Login for Business configuration ID |
| `META_CONNECT_REDIRECT_URI` | No | Defaults to `PUBLIC_BASE_URL` + `/api/v1/meta/connect/callback/`; must match the console registration exactly |
| `META_CONNECT_APP_RETURN_URL` | No | Defaults to `annalakshmi://meta-connect`; keep in sync with the mobile scheme |
| `META_WHATSAPP_REGISTER_PIN` | No | Optional PIN used if a connected number needs registration; leave unset unless your setup requires one |

If the required values are missing, connect is simply unavailable:
the start endpoint returns `503` with code
`meta_connect_not_configured`, the app shows the manual-fallback
note, and everything else (including manual token paste) keeps
working. Local development needs none of these variables.

Connected tokens are stored per program, Fernet-encrypted with
`PROGRAM_SECRETS_ENCRYPTION_KEY` like manually pasted tokens, and are
never returned by the API (see [api.md](api.md)). Back that key up;
losing it means supervisors reconnect or re-enter tokens.

### 7. Access level, App Review, and tech-provider status

This is the part to get right before promising one-tap connect to
other organisations:

- **Your own organisation's accounts:** with the app in development/
  standard access, people with a role on the app/Business (admins,
  developers, testers) can connect Business accounts, WABAs, and
  Pages belonging to that same business. This is enough for the
  operating organisation's own programs.
- **Other organisations' programs:** letting supervisors from
  *other* businesses connect *their* WABAs/Pages through your app
  requires **advanced access** to the permissions above, which
  means **App Review** (screencasts showing each permission in use,
  privacy policy, data-handling answers) plus **business
  verification** of the app-owning business. For WhatsApp Embedded
  Signup onboarding of other businesses, Meta also expects
  **tech-provider** status (Meta's programme for providers building
  WhatsApp onboarding for other businesses; current name/requirements
  in Meta's docs). Plan for review lead time and possible
  resubmissions; do not launch multi-organisation onboarding on
  standard access and hope.
- **Business verification** also matters per WABA: unverified
  businesses face lower messaging limits and restrictions on display
  names/numbers. Each program's organisation should verify its own
  Business account.
- **Templates are still per WABA.** Connect does not copy or approve
  templates. Every connected WABA needs its own approved templates
  (OTP authentication template included) before business-initiated
  sending works outside the 24-hour window.
- **Messaging limits and quality** are per phone number/WABA:
  new numbers start at a low daily unique-recipient tier that rises
  with quality rating, volume, and verification. Stagger Signup
  offer bursts, honour opt-outs immediately, and watch quality
  rating in WhatsApp Manager — connecting a number does not raise
  its limits.

Until advanced access is granted, supervisors from other
organisations can still use the manual token-paste fallback with
tokens from their own Meta app/system user.

### Operator checklist

- [ ] Business-type Meta app under the organisation's Business
      account, two+ admins
- [ ] WhatsApp + Facebook Login for Business products added
- [ ] Embedded Signup configuration created; ID in
      `META_EMBEDDED_SIGNUP_CONFIG_ID`
- [ ] Facebook Login configuration created; ID in
      `META_FACEBOOK_LOGIN_CONFIG_ID`
- [ ] Only the permissions in the table above requested
- [ ] Redirect URI registered exactly; app domains + privacy policy
      URL set
- [ ] Webhook callback/verify token set, `messages` subscribed
- [ ] `META_APP_ID` / `META_APP_SECRET` in host secret manager
- [ ] Test connect on staging with a test Business/WABA/Page:
      connect, select asset, test buttons, disconnect, reconnect
- [ ] Confirm connected channel is still off/dry-run until a
      supervisor enables it
- [ ] App Review / advanced access / tech-provider path decided
      before onboarding other organisations
