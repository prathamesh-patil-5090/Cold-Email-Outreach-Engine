# Outreach engine

Python side of the Client Leads pipeline. The Grok bot finds prospects and writes the research columns. This package checks the email, fills the email sequence, and schedules it in each mailbox's Zoho Outbox. India uses seven mailboxes and four touches. International uses 15 mailboxes and three touches, described under [International](#international).

The sheet is allowed to be empty. If the `Lead ID` header or a later column is not there yet, the commands stop and change nothing. When the bot appends `LEAD-057` and the rest, the same commands pick those rows up.

`prathamesh@pratz.is-a.dev` is the reply inbox. It is not used for cold sends.

## What each side writes

| Columns | Who |
| --- | --- |
| A–K and T (`Lead ID` through `Short Workflow Topic`, plus `Notes`) | `outreach find --write`, or the Grok bot |
| L–P (`Subject Line` and the four emails) | `outreach assemble` |
| G and T, email check note | `outreach verify` |
| C, D, Q, R, S when an email is scheduled or sent | `outreach schedule --confirm` and `outreach sync` |

Verification calls the mailbox API in `EMAIL_VERIFY_URL`, plus `config/disposable_domains.txt`. There is no separate verified column. Only a mailbox that exists is stored as `Email check: VALID (mailbox exists; …)` in Notes. A missing mailbox, a catch-all domain, or any other unconfirmed result sets Outreach Status to `Invalid Email`. An older `Email check: VALID` note that only recorded an MX host stays off the send queue until Verify confirms the mailbox. Rows with no email yet are left alone.

Day 0 through Day 14 are the same copy as `LEAD-002` onward. Subject is `Question about {Company}'s {topic}`. Follow-ups go out after 4, then 4, then 6 business days, which is the gap already on the tracker (19 Nov → 25 Nov, 20 Nov → 26 Nov). Weekends are skipped. Sends only run Monday–Friday, 09:30–10:30 Asia/Kolkata. Each mailbox waits one minute between sends. Different mailboxes send in parallel.

## Setup

On macOS or Linux:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
pip install -e ".[dev]"
cp .env.example .env
```

On Windows PowerShell:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
copy .env.example .env
```

### Google service account (`service-account.json`)

Your Google login can open the sheet in the browser. The Python worker cannot use that login. It needs a **service account** JSON key, then the sheet must be shared with that robot email as Editor.

1. Open [Google Cloud Console](https://console.cloud.google.com/) and create or pick a project.
2. **APIs & Services → Library** → enable **Google Sheets API**.
3. **APIs & Services → Credentials → Create credentials → Service account**.
   - Name it something like `outreach-engine`.
   - Skip optional roles. Click **Done**.
4. Open the new service account → **Keys → Add key → Create new key → JSON**.
5. Download the file and move it into this repo as `service-account.json` (already in `.gitignore`):

```bash
cp ~/Downloads/your-project-xxxxx.json ./service-account.json
```

6. Open the JSON and copy `client_email` (looks like `outreach-engine@your-project.iam.gserviceaccount.com`).
7. In the Google Sheet, click **Share**, paste that email, set role to **Editor**, uncheck “Notify people”, then Share.
8. In `.env`:

```bash
GOOGLE_SERVICE_ACCOUNT_FILE=./service-account.json
```

India reads and writes the `Outreach Tracker` tab of Client Leads status (`10bG1KRHdNJBlngmKfxe71thZ5IkMk2wUvJBbhxXV_K8`), set in `config/settings.yaml`. The Test spreadsheet is only used for dedupe. The service account needs Editor access, and a send is refused without it. Override with `SPREADSHEET_ID=` in `.env` if you switch sheets later. `SMTP_HOST` defaults to `smtp.zoho.in`.

### Postgres mirror

Set `DATABASE_URL` in `.env` (Neon / any Postgres). Then:

```bash
outreach sync-db
```

That creates `leads` + `send_events` (see `sql/schema.sql`) and upserts every current sheet row. `verify`, `assemble`, and a confirmed `send` also sync when `DATABASE_URL` is set.

### Zoho app passwords (Playwright)

All seven outreach mailboxes share one Zoho web login password. Put that in `.env` as `ZOHO_LOGIN_PASSWORD`, then:

```bash
pip install -e ".[zoho]"
playwright install chromium
python scripts/fetch_zoho_app_passwords.py
```

A Chromium window opens for each mailbox, signs in at `accounts.zoho.in`, opens [Security → App Passwords](https://accounts.zoho.in/home#security/app_password), clicks **+ Generate New Password**, and writes the result into the matching `ZOHO_APP_PASSWORD_...` line in `.env`. If Zoho asks for MFA/CAPTCHA, complete it in the window (default wait 120s).

```bash
python scripts/fetch_zoho_app_passwords.py --only p.patil@pratz.is-a.dev
python scripts/fetch_zoho_app_passwords.py --campaign international
python scripts/fetch_zoho_app_passwords.py --dry-run
```

The reply inbox does not need an app password. App passwords are only used by `outreach send`, the older SMTP path.

### Zoho Outbox

The engine schedules mail through the Zoho Mail API. Each email waits in its mailbox's Outbox and Zoho sends it at its time, so this computer can be off by then. Set it up once:

1. Open the [Zoho API Console](https://api-console.zoho.in/), choose **Add Client → Server-based Applications**, and enter:
   - Homepage URL: `http://localhost:8799`
   - Authorized Redirect URI: `http://localhost:8799/zoho`
2. Put the client ID and secret in `.env` as `ZOHO_CLIENT_ID` and `ZOHO_CLIENT_SECRET`.
3. Connect the mailboxes. A browser window opens for each one. Press **Accept** on Zoho's page. The two reply inboxes are included so that replies are noticed.

   ```bash
   python scripts/connect_zoho.py
   ```

   This also sets each account's Reply-To to the campaign's reply inbox. Zoho may email that inbox a confirmation link. Tokens are stored in `data/zoho_tokens.json`, which is not committed.
4. Check the timing. This sends two test emails to your own reply inbox and takes 15 to 30 minutes.

   ```bash
   outreach zoho-check
   ```

   Zoho's documentation and its reported behaviour disagree on whether dates are day first or month first. The check finds out by waiting for a real email to go out on time. It also confirms threading and Reply-To. Scheduling stays off until it passes. It cannot run on a date such as 1 January, where day and month are equal.

## Commands

```bash
pnpm dev                 # bridge on 127.0.0.1:8765 and UI on 127.0.0.1:3001
outreach ui              # JSON bridge only, at http://127.0.0.1:8765
# then, in web/: npm run dev   → http://127.0.0.1:3000
outreach find            # Brave search for 5 new leads; prints rows, writes nothing
outreach find --write    # append those research rows (A–K and T). L–S stay blank
python scripts/find_leads.py --write
outreach prompt          # discovery prompt for the Grok bot, with today's date filled in
outreach status          # headers, lead count, and anything still missing
outreach verify          # MX-check queued rows
outreach assemble        # fill L–P with a rotating template variant + copy QA
outreach check           # re-QA assembled copy; mark bad rows Needs Review
outreach sync-db         # upsert sheet rows into Postgres
outreach schedule            # what is due by each mailbox's next window. Does not contact Zoho
outreach schedule --confirm  # put those emails in the Zoho Outbox
outreach sync                # mark sent emails on the sheet, take back stopped ones
outreach zoho-check          # one-time timing test
outreach send            # older SMTP path: dry-run of today's queue
outreach send --confirm  # older SMTP path: send during the window
outreach run             # verify, assemble, check, then print the send plan
outreach run --confirm   # verify, assemble, check, and send
```

`pnpm dev` from the repo root starts both. It uses Node, so it runs in PowerShell as well as macOS and Linux. `outreach ui` starts only the JSON bridge on `127.0.0.1:8765`. The Next.js app in `web/` runs on `127.0.0.1:3001` under `pnpm dev` and proxies to that bridge. Today opens one Prepare and schedule dialog: verify mailboxes, write the sequence, then type `SCHEDULE`. Scheduling runs in the background for a few minutes, and Today shows its progress, its result, and what is waiting in the Outbox. Keep `pnpm dev` running until it finishes. Verify and Assemble write the same way as the commands. Find checks dedupe, then writes A–K and Notes only.

`outreach find` opens Brave, searches Maharashtra, Gujarat, and Bengaluru manufacturers, and drops anyone already on this tracker or the older Test spreadsheet. It reads the company's contact, about, team, and brochure pages first. A personal address printed on that site wins. A shared inbox printed under a named person is next. A personal address that shows up only on a directory is noted and not used. The finder never invents a `firstname@domain` address. `--write` appends the rows. Subject and the four emails stay blank.

`assemble` picks stable subject / Day 0 / Day 4 / Day 8 / Day 14 variants from the Lead ID (so the same row does not reshuffle). Copy QA rejects buzzwords, broken topic phrases, missing company/name joins, links/HTML, and overlong Day 0 bodies. Failures stay off the send queue as `Needs Review`.

`--once` sends a single email. `--max-sends N` caps a run. `--ignore-window` is only for a deliberate send outside business hours.

### How scheduling decides

Run it once per send day, before or during the window. It fills the next open window of each mailbox, follow-ups first, within the daily cap and the gap between emails. What does not fit waits for the next run.

Before scheduling, it reads Sent, Outbox, and Inbox of every connected mailbox. A lead is left out when:

- an email to that address is already in an Outbox,
- a new lead already has an email in Sent,
- Sent has an email newer than the sheet's Last Action Date,
- the earlier email is not in the assigned mailbox's Sent folder,
- the lead, or someone else at a company domain used by only that lead, has replied. The status becomes `Replied`. For an out-of-office message, set the status back and it continues.

`Scheduled - Day N` means the email is in the Outbox. `outreach sync`, or Check Zoho on Today, changes it to `Sent - Day N` once it is in Sent. It also deletes the email from the Outbox when the lead has replied or its status was set to `Replied`, `Closed`, or `Stopped`. That only happens when sync runs, so run it before the window opens. Scheduling runs it first by itself.

An email you stop inside Zoho becomes `Stopped` on the sheet and is not scheduled again. Most bounces are not detected. Set those leads to `Bounced`. A lead with `Excluded` in Notes is never sent.

The SMTP path cannot reply to a sequence whose `Message-ID` is a Zoho number, so it skips those. Do not use both paths for the same leads.

A send is written to `data/send_state.json` before SMTP returns is treated as unconfirmed and is not retried automatically. If the Sent folder shows it did not go out, run `outreach send --confirm --retry-unconfirmed`.

## Caps

| Phase | Per mailbox / day | Gap on one mailbox |
| --- | --- | --- |
| Days 1–7 from 2026-11-19 | 5 | 1 minute |
| Days 8–14 | 10 | 1 minute |
| Day 15+ | 16 | 1 minute |

The daily count includes rows already marked sent today, so a second run does not add another 35 on top of a batch that already went out.

## International

Put `--campaign international` before the command name, or pick International in the UI. Settings are in the `international` block of `config/settings.yaml`.

| Region | Domain | Window in winter (IST) | Days |
| --- | --- | --- | --- |
| UAE | `pratzconnect.is-a.dev` | 11:00–14:00, Friday 10:30–12:00 | Monday–Friday |
| UK | `pratzintl.is-a.dev` | 14:30–17:30 | Tuesday–Friday |
| US | `pratzglobal.is-a.dev` | 19:00–22:00 | Tuesday–Friday |

Windows are stored in the recipient's timezone. While the UK and US are on summer time, those two open one hour earlier in IST.

- **Caps:** 5 a day per mailbox, so up to 25 a day per domain and 75 in total. The Daily cap box on Today can lower this. To go higher, raise `daily_per_mailbox` in `config/settings.yaml`. Each mailbox waits a random 3–5 minutes between sends.
- **Region:** Notes must contain `Region: UAE`, `Region: UK`, or `Region: US`. A `.ae` or `.uk` address also counts. A lead with no region is not sent.
- **Touches:** Day 0, Day 3, and Day 7. A date outside the region's send days moves to the next one. Day 3 is stored in the `Day 4 Follow-up 1` column and Day 7 in `Day 8 Follow-up 2`. `Day 14 Close Loop` stays blank. Follow-ups go before new Day 0 emails.
- **Addresses:** only a mailbox the verifier confirms is queued. Free mail domains such as Gmail are rejected.
- **Opt-out:** every touch ends with the postal address and an unsubscribe line. A reply is noticed and stops the follow-ups. Set the lead to `Closed` when it was an unsubscribe.
- **Copy:** plain text, under 75 words before the signature and footer, no links, and no prices on Day 0. It uses the company, first name, industry, and one specific service.

```bash
outreach --campaign international find --region uk
outreach --campaign international schedule
```

Replies from all three domains go to `prathamesh@pratzglobal.is-a.dev`.

## Tests

```bash
pytest
```
