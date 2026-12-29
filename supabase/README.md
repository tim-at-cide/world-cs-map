# Accounts and teams (Supabase)

The database behind sign-in and workspaces (table `teams`): a private one for everyone and shared ones, each with a scouting list, scout reports (table `needs`, with their players in `need_players`), notes and lineups. The site stays on GitHub Pages and talks to Supabase from the browser.

- `migrations/` – the database, in order. The row level security in here is what keeps a team's list private, since the key in the page is public.
- `tests/page.js` – the same in a real browser: signing in, inviting, saving, on computer and phone sizes.
- `functions/leetify/` – Leetify stats for one player, asked for live. Needs the secrets `LEETIFY_API_KEY` and `FACEIT_API_KEY` under Edge Functions → Secrets. Keeps answers in memory for at most 7.5 hours.
- `emails/code.html` – the email with the code. Pasted into Supabase by hand, see Settings.
- `tests/run.py` – acts as teammates, outsiders and visitors and checks what each can reach. Run it after every change: `python3 supabase/tests/run.py "host=... user=postgres"` (any local Postgres, makes and drops its own database).

Leftovers nothing uses any more: the table `reports` (written verdicts from the first version, not scout reports), `tracked_players.label` and `tracked_players.spot_id`, `needs.role`.

## Rules

- **Never in this repo or a page:** the `service_role` / secret key, the database password, the Discord client secret. Only the project URL and the publishable key belong in the page.
- **No FACEIT or Leetify figures in the database**, only the site's key for a player and the nickname. `private.leetify_marks` holds a yes or no per talent (has Leetify stats), wiped after 7.5 hours because of Leetify's 8-hour rule.
- Sign in with the PKCE flow (`flowType: "pkce"`): the site uses the part of the address after `#` for its own pages, and the default flow puts the sign-in there.

## How the site is used

- `public.count_visit()` adds one to a daily total in `private.visit_counts` (what, where the visit came from, phone or not). `COUNT` in `index.html` calls it, at most once per thing and visit, only on playerpool.app. Never add an id, an IP address, a time of day, a search text or a player to it: `privacy.html` promises that.
- A new thing to count: `COUNT("do:…")` on the page, the name in the function's list, a line in `numbers.html` and, if it's a new kind, in `privacy.html`.
- Anyone can call the function, so someone could push the numbers up. They're for learning, not for proof.
- `numbers.html` shows them through `visit_numbers()`, only to the accounts in `private.admins` (added by hand in the SQL editor).
- Links in posts: `https://playerpool.app/?from=x-awp`. Lowercase letters, numbers and hyphens, at most 40.

## Settings

- Authentication → URL Configuration: Site URL and redirect URL `https://playerpool.app/` (its own domain since Dec 2026; https://tim-at-cide.github.io/world-cs-map/ forwards there).
- Authentication → Sign In / Providers → Discord: client ID and secret from Discord's developer portal, whose redirect is `https://<project>.supabase.co/auth/v1/callback`.
- Authentication → Sign In / Providers → Email: on, "Confirm email" on, codes last 3600 seconds.
- Authentication → Emails → SMTP: Resend (`smtp.resend.com`, port 465, user `resend`, password = a Resend API key that may only send), from `login@playerpool.app`, sender name `Playerpool`. Supabase's own sender only reaches the project's members. The free plan sends 100 a day; Supabase's limit is 30 an hour (Authentication → Rate Limits).
- Authentication → Emails → Templates: **both** "Confirm sign up" (new people) and "Magic link or OTP" (the rest) hold `emails/code.html` (pasted as source, not as text), with the subject `{{ .Token }} is your Playerpool code`.
- `private.no_password()` keeps passwords out of `auth.users`, and `private.drop_unused()` deletes accounts whose code was never used.
- Authentication → OAuth Server: on, with dynamic client registration and Authorization Path `/connect` (`connect.html`), so AI assistants can sign people in. `public.check_request()` keeps their tokens to reading: see `migrations/20261225190000_ai_sign_in.sql`.
- The free plan pauses a project after a week without use and has no backups, so there are copies, see below.
- `private.tick()` (every 3 hours) and `private.backup()` (nightly) run through pg_cron. What happened: `select * from private.runs order by at desc`.

## News by email

Nothing is sent yet, only the yes is collected: a box in the welcome window and under Settings, off until ticked.

- Who to send to: `select * from private.news_list()`, taken fresh before every send.
- Every email needs a working way to say no (a link, and an address that answers), and who it's from. Someone who says no there gets a row in `news_consent` with `yes = false`.
- Send from another address than the sign-in codes (`news@…`), so complaints about one don't stop the other.
- New words next to the box: change `NEWS_ASK` and `set_news()` together. Old rows keep the old words.

## Copies of the workspaces

- Every night `private.backup()` makes a copy in the same database (`private.backups`), and `private.copy_outside()` sends it to a second Supabase project, "Playerpool backup" (`ytsxscpgrnvqmsxnnskt`, Stockholm). Both keep seven days. In the second one the old ones only go when a new one arrives.
- `backup/setup.sql` is all there is in the second project. The main database can add today's copy there and nothing else. The key is in the main project's vault (`backup_key`) and was made there; the second project has its SHA-256 (`private.writer`). To change it: `vault.update_secret`, then put the new hash in `private.writer`.
- `.github/workflows/backup-check.yml` asks every day for the date of the newest copy and fails when it's over two days old. Failed sends are in `private.runs`.
- **Putting something back:** `backup/restore.sql`, one workspace or all, in the same project or a new one. It only adds what's gone.
- A new table or column that people write in: add it to `private.backup()` and `restore.sql`. `tests/backup.py` tries it all, also "everything is lost and people sign in to a new project".
- Both projects are in the same Supabase account, so this doesn't help if the account itself is lost.
