# Home Records

A private household records tracker that runs in one Docker container.

- **48 forms in 15 sections**: people and emergency contacts, property, mortgage and loans, insurance, contracts and services, home systems, accounts (reference only), taxes, legal and estate, medical, children, vehicles, valuables, documents and NAS, and an emergency guide for your spouse.
- **Dashboard**: overdue and upcoming renewals (insurance, warranties, contracts, passports, maintenance ...), and records not reviewed in a year.
- **Excel in and out**: one workbook with a sheet per form (with dropdowns), edit in Excel and import it back.
- **NAS links**: every record has a "Document link" field. The app checks that the file exists on your mounted NAS folder and can build a clickable share link.
- **Safe by design**: account, policy and card numbers are "last 4 only"; the app refuses full SSNs and card numbers in text fields. Never store passwords here - keep them in a password manager and record *where* they are.

Stack: Python 3.12, Streamlit, SQLite (one file), openpyxl.

## Run it

```bash
cd home-records
cp .env.example .env          # then edit .env: PUID/PGID, NAS_PATH
mkdir -p data                 # already there if you unzipped this folder
docker compose up -d --build
```

Open <http://localhost:8510> (or `http://<server-ip>:8510` from another device on your network).

Useful commands:

| Task | Command |
| --- | --- |
| See logs | `docker compose logs -f` |
| Stop | `docker compose down` |
| Restart after editing `schema.yaml` or `.env` | `docker compose up -d --force-recreate` |
| Update after code changes | `docker compose up -d --build` |

Isolation: this stack is named `household-records` (project, image, container and network `household-records_default`) and publishes only port 8510. It does not touch other containers. Run `docker compose` commands from this folder only, and avoid `docker system prune` / `docker rm -f $(docker ps -aq)`, which affect everything on the host.

### Settings (`.env`)

| Variable | Meaning |
| --- | --- |
| `AUTH_DISABLED` | `0` (default) = sign-in required. `1` switches sign-in off (testing only). |
| `PUID` / `PGID` | Your user and group IDs (`id -u`, `id -g`). On macOS Docker Desktop the defaults are fine. If the app says it cannot write to `data`, fix these. |
| `NAS_PATH` | Folder on the Docker host that holds your documents (a mounted NAS share). It is mounted **read-only** at `/nas`. |
| `NAS_SHARE_BASE` | Optional web address of the same folder. The record's relative path is added to it to make a clickable link. |
| `PORT` | Port on your machine (default 8510; the container itself still uses 8501 internally). |

### Using your NAS

1. Mount the NAS share on the machine that runs Docker (macOS: Finder > Connect to Server, it appears under `/Volumes/...`; Linux: mount SMB/NFS, e.g. `/mnt/nas/Documents`).
2. Put that folder in `.env` as `NAS_PATH`.
3. In a record's **Document link**, type the path *inside that folder*, e.g. `Home/Insurance/2026-policy.pdf`. The record list shows ✅ found / ⚠️ not found.
4. For a link you can share with your spouse, set `NAS_SHARE_BASE` to your NAS's file-sharing address, or paste a share URL from the NAS (File Station, Synology Drive, QNAP, ...) straight into the Document link field.

If the container runs **on** the NAS (Synology Container Manager, QNAP Container Station, Unraid ...), set `NAS_PATH` to the shared folder's real path on the NAS, for example `/volume1/Documents`.

## Look and feel

The design follows the Ledgerly app: navy sidebar with collapsible sections (Overview, one section per group of forms, Setup), white cards, an eyebrow label above each page title, and a centered sign-in. The colours live in `.streamlit/config.toml` and the styling in `app.py`. To show your own logo in the sidebar, put a PNG at `assets/logo.png` and rebuild.

## Signing in

- **First visit:** the app asks you to create the administrator account: username, password (12+ characters), then add the account to an authenticator app (Google Authenticator, Microsoft Authenticator, Authy, 1Password ...) by scanning the QR code or typing the setup key. Save the 8 **recovery codes** it shows (each works once if you lose your phone) and confirm with a first code.
- **Every visit:** username, password and the 6-digit code from the app. Five wrong attempts lock that account for 15 minutes. A code can be used only once.
- **More people:** Backup & settings > Accounts > *Add a person* (they get their own authenticator). The same page lets you change your password, reset an authenticator (new phone) or remove an account.
- **Locked out or lost phone and recovery codes?** On the Docker host:
  `docker compose exec household-records python -m core.users reset <username>` prints a new setup key and recovery codes (and unlocks the account). Also available: `list` and `delete <username>`.
- You are signed out when you close or reload the browser tab, or after 30 minutes of inactivity (`SESSION_MINUTES`).

## Excel

Sidebar > **Export / Import**.

- *Download all records*: every form as a sheet, plus a **Renewals** sheet.
- *Download blank template*: headers and dropdowns only.
- *Import*: keep the **ID** column. Rows with an ID update that record; rows with a blank ID are added. Leave "Check only" ticked first to see what would change; bad rows are listed and skipped, good rows are not blocked.
- A ready-made `Home_Records_Template.xlsx` is included in this folder.

## Changing the forms

Open `schema.yaml`. Each form is a few lines:

```yaml
- key: subscriptions
  label: Subscriptions
  fields:
    - [service, Service, text, {required: true}]
    - [cost, Cost, number]
    - [renewal_date, Next renewal, date, {renewal: true}]   # shows up on the Dashboard
```

Restart (`docker compose up -d --force-recreate`). New fields are added to the database automatically; removing a field only hides it, saved data stays. Field types: `text longtext date number select path url phone last4`. Every form also gets Status, Owner, Remind me (days), Document link, Last reviewed and Notes.

## Backups

- Automatic: one copy per day in `data/backups/` (last 14 kept).
- Manual: sidebar > **Backup & settings** > download the database.
- Restore: stop the container, replace `data/home_records.db` with a backup, start it again.
- Back up the `data` folder with your normal NAS backup too.

## Security

- Sign-in uses username + password + authenticator code, but there is **no HTTPS**. Keep it on your home network or behind a VPN / reverse proxy with HTTPS (Nginx Proxy Manager, Caddy, Tailscale). Do not expose port 8510 to the internet.
- The NAS folder is mounted read-only; the app never changes your documents.
- Store *where* sensitive things are (safe, password manager), not the secrets themselves.
- Treat the Excel export and the database backup as sensitive files.

## Developing / tests

```bash
python -m unittest discover -s tests -v     # data layer: forms, validation, database, Excel, reminders, NAS links
```
