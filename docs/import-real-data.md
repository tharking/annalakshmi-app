# Importing real data (`import_real_data`)

Operator-run management command that loads the real volunteer list,
organizers, and past services from CSV files. The CSVs are **never
committed** — paths are arguments, and the files live wherever the
operator keeps them (not in this repo). Re-running the same files
is idempotent: people dedupe by phone, services by
family + date + shelter.

Everyone is presented at one of two levels — **Organizer** or
**Volunteer** (see [roles.md](roles.md)). Imported organizers get
both backend organizer roles (program supervisor + coordinator of
every shelter), so they present as Organizer with all-shelter scope
and setup access. Imported volunteers are phone-only records
(family + primary member, no login account) with WhatsApp opt-in
`unknown`: blocked from business-initiated messages until the
welcome flow / an attestation records a basis. The import never
attests opt-in, never sends or queues a welcome message, and never
overrides an existing opt-in/opt-out or a removed membership.

## CSV formats

Header row required; headers are case-insensitive and may use
spaces/hyphens instead of underscores. Extra columns are ignored.

**Volunteers** (`--volunteers`): `phone` (required; aliases
`mobile`/`whatsapp`/`phone_number`), `name`, `family_name`,
`email`, `shelter` (nearby shelter name or slug; family also mapped to shelters within 10 miles), `city`,
`area`. A blank name/family name uses the phone number as the
name. Duplicate phones inside the file are counted and skipped.

**Organizers** (`--organizers`): `phone` (required), `name`
(blank = phone number). No family/volunteer profile is created.

**Past services** (`--services`): `date` (required,
`YYYY-MM-DD` or `MM/DD/YYYY`), `shelter` (required, name or slug
in the program — add unknown shelters in the app first), `phone`
and/or `name`/`family_name`, `meals` (optional; defaults to the
shelter's `meals_needed`). Each row creates the completed shift
(shelter + date), a completed assignment, and a verified service
record, so history and awards count it. A service row for someone
not in the volunteers file creates their volunteer record too
(phone-only, or name-only when no phone is given).

Ambiguous or invalid rows (unknown shelter, bad date/phone/meals,
a phone in several families, a name matching several families, a
phone contradicting the named family) are errors. The whole run
is one transaction: any error rolls everything back. Fix the CSV
and re-run.

## Staging

Run inside the staging backend service (Railway shell / one-off
command) with the CSVs uploaded to that environment. Dry-run
first and read the counts; `--replace-demo` removes the seeded
demo families and 555 demo logins (shelters/menus/shifts stay).
Nothing is ever deleted without `--replace-demo`.

```bash
# 1. Dry run: counts + errors, writes nothing
python manage.py import_real_data \
  --volunteers /path/to/volunteers.csv \
  --organizers /path/to/organizers.csv \
  --services /path/to/services.csv \
  --replace-demo --dry-run

# 2. Real run (same command without --dry-run)
python manage.py import_real_data \
  --volunteers /path/to/volunteers.csv \
  --organizers /path/to/organizers.csv \
  --services /path/to/services.csv \
  --replace-demo
```

Add `--program <slug>` to import into a non-default program.
Any subset of the three files may be passed. Re-running the real
command afterwards is a no-op (created counts drop to 0,
duplicates/existing counts rise).

## Production

The command **refuses to run** when `APP_ENVIRONMENT=production`
unless `--confirm-production` is passed. Dry-run first, read the
counts, then run for real. `--replace-demo` is only needed if
demo data somehow reached production.

```bash
# 1. Dry run in production (still needs the confirmation flag)
python manage.py import_real_data \
  --volunteers /path/to/volunteers.csv \
  --organizers /path/to/organizers.csv \
  --services /path/to/services.csv \
  --dry-run --confirm-production

# 2. Real run
python manage.py import_real_data \
  --volunteers /path/to/volunteers.csv \
  --organizers /path/to/organizers.csv \
  --services /path/to/services.csv \
  --confirm-production
```

## Output

One `key=value` count per line (`volunteers_created`,
`organizers_existing`, `services_duplicate`, `demo_families_removed`,
`errors`, …) plus one `ERROR …` line per bad row (row number and
reason; phone numbers are masked). Exit is non-zero when any row
errored, and in that case nothing was written.

## Railway staging (no shell): env-triggered import

Set privately in the Railway dashboard (never committed), redeploy,
read counts in deploy logs, then unset and redeploy:

- `IMPORT_REAL_DATA_B64` — base64 zip of the three CSVs
- `IMPORT_REAL_DATA_MODE` — `dry-run` first, then `run`
- `IMPORT_REPLACE_DEMO` — `true` to remove demo data

Entrypoint runs `import_real_data_env` after migrations when the
variable is set. Staging/local only; refuses production.

## Railway staging (no shell): staff zip-upload endpoint

Preferred over the env-var path: upload the zip directly with a
staff/superuser token. Organizers without staff access get 403.
Response and logs are counts only — no names or phone numbers.

```bash
cd /private/import/folder   # organizers.csv services.csv volunteers.csv
zip import.zip organizers.csv services.csv volunteers.csv

# Dry run first (writes nothing)
curl -s -X POST https://backend-staging-62aabd55.up.railway.app/api/v1/admin/import-real-data/ \
  -H "Authorization: Token <STAFF_TOKEN>" \
  -F file=@import.zip -F mode=dry-run -F replace_demo=true

# Real run
curl -s -X POST https://backend-staging-62aabd55.up.railway.app/api/v1/admin/import-real-data/ \
  -H "Authorization: Token <STAFF_TOKEN>" \
  -F file=@import.zip -F mode=run -F replace_demo=true
```

Fields: `file` (zip, any subset of the three CSVs), `mode`
(`dry-run` default, or `run`), `replace_demo`, optional `program`
slug. Production refuses without `confirm_production=true`.

## Name cleanup after import

History rows often name a whole cooking group in one field
("Person One, Person Two, Person Three") and roster rows may have
no name, leaving the phone number as the name. Import now splits
multi-person names into individual family members at import time
(history stays with the family). For data imported before that,
run the idempotent cleanup (dry-run first):

```bash
python manage.py cleanup_names --dry-run \
  --resolved-names phone-name-resolution.csv
python manage.py cleanup_names \
  --resolved-names phone-name-resolution.csv
```

`phone-name-resolution.csv` is `phone,resolved_name` resolved
privately from WhatsApp contacts/roster; it is applied only where
the current name is the phone number itself. Cleanup also strips
WhatsApp "~" push-name markers, merges exact name-variant
duplicate families when exactly one has a phone, and flags
remaining phone-as-name families in notes ("Name needed (Core
cleanup)") instead of inventing names. Counts only are printed.

On Railway staging (no shell), staff token + optional CSV upload:

```bash
curl -s -X POST https://backend-staging-62aabd55.up.railway.app/api/v1/admin/cleanup-names/ \
  -H "Authorization: Token <STAFF_TOKEN>" \
  -F file=@phone-name-resolution.csv -F mode=dry-run
# then mode=run
```

## Same-name merge + same-Signup parties

Same full name usually means the same person (Kamal, Dec 20,
2026), and several people mapped to one Signup likely cooked
together and served several shelters. The idempotent
`merge_duplicates` command (dry-run first) merges exact
normalized full-name families — single first names, generic
names and phone-as-name records are never merged; multiple
phones are all kept as contact numbers and flagged in family
notes for Core review — then links each past Signup's cooks into
one completed cooking party (Organizer family hosts when present,
others are accepted guests; existing service records link to the
party, shelters/meals unchanged, no history duplicated).

```bash
python manage.py merge_duplicates --dry-run
python manage.py merge_duplicates
# --skip-parties / --skip-merge run one half only
```

On Railway staging (no shell), staff token:

```bash
curl -s -X POST https://backend-staging-62aabd55.up.railway.app/api/v1/admin/merge-duplicates/ \
  -H "Authorization: Token <STAFF_TOKEN>" -F mode=dry-run
# then mode=run
```

Counts only are printed/returned. Production refuses without
`confirm_production=true`.
