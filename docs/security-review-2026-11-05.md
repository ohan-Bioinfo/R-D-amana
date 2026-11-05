# Security & Structure Review — 2026-11-05

Reviewer role: IT security/management pass over the R&D analytics repo
(`ohan-Bioinfo/R-D-amana`) and the host `lab-PowerEdge-R740xd`
(192.168.8.162, eno1). Read alongside `docs/change-notes-2026-11.md`.

## Executive summary

The pipeline code itself is in good shape (no DB credentials, tests exist, live
data read-only). The real exposure is **operational**: the GitHub repo is
**public** and contains both live credentials and municipality lab data; the
host firewall is off with SMB exposed; and the dashboard currently has no
authentication at all. Four P0 items need owner decisions this week — none of
them require code changes beyond what the repo already supports.

## P0 — Critical (owner action this week)

| # | Finding | Evidence | Recommendation |
|---|---------|----------|----------------|
| 1 | **Public GitHub repo publishes app credentials** | Repo `visibility: public`; `server.py:20` `USERS = {"alhanof": "alhanouf112", "amjad": "amjad112"}`; cookie gate is a static token (`TOKEN = "ok"`, `server.py:31`) — anyone reading the source can bypass sign-in entirely | Rotate both passwords **and any reuse elsewhere** (they follow the same `<name>112` pattern as the sudo password — assume reuse). Inject via `AUTH_USERS` env (already supported, `server.py:23-24`) or a `.env` (now gitignored). Scrub history (BFG/git filter-repo) after rotation — old commits keep the secret otherwise. |
| 2 | **Public repo exposes municipality lab data** | 54 committed parquets (`Lims-data-retrived/cleaned_recovery/**`, `microbiology/cleaned`, `chemistry/cleaned`), `Import-Samples.xlsx`, and all HTML reports contain establishment/facility names, license numbers, and full test results | Make the repo **private** (free on GitHub; keeps collaborator access) or split data to a private repo / GitHub Release assets. If it must stay public, purge data files from history — note they remain in fork/clone copies either way. |
| 3 | **Dashboard has no authentication** | Sign-in was removed 2026-10-19 (see `.remember/today-2026-10-19.done.md`); `server.py` serves everything to anyone who can reach `:8080`, which includes every device on the Tailscale tailnet (khalid's 3 devices, t-server) | Re-enable the built-in sign-in (it exists in git history) or put the dashboard behind Tailscale ACLs so only your account reaches `100.82.89.5:8080`. LAN exposure is a policy call — but the tailnet is not "your" network alone. |
| 4 | **Weak sudo password, shared in chat** | `lab` sudo = `1122`, disclosed in plain text (this session) | Change to a long random passphrase; never share via chat. Audit who has it. |

## P1 — High (this month)

| # | Finding | Evidence | Recommendation |
|---|---------|----------|----------------|
| 5 | **Host firewall inactive; SMB exposed** | `ufw status` = inactive; `smbd` active, ports 139/445 listening on all LAN interfaces | `sudo ufw default deny incoming && sudo ufw allow 22/tcp && sudo ufw allow 8080/tcp && sudo ufw enable`. If SMB isn't needed, `sudo systemctl disable --now smbd nmbd`. (Dashboard note: ufw being inactive is also what wasted ~2h on the 2026-11-05 "outage" — see change-notes.) |
| 6 | **SSH password auth on defaults** | No `PasswordAuthentication` directive in `sshd_config.d/`; port 22 open to the LAN | Set `PasswordAuthentication no` + install a key for the `lab` user (only an empty `authorized_keys` exists today); otherwise a LAN brute-force is a matter of time. Keep console/iDRAC access as the break-glass path. |
| 7 | **No backup strategy visible** | 899 GB of cleaned data + a 115 MB git repo on a single 43 TB disk (`/dev/sdb1`); no backup jobs in the crontab | Nightly `restic`/`rsync` of `cleaned*/`, `Lims-data-retrived/cleaned_recovery`, `*.xlsx`, and the bare git repo to a second disk/NAS. Test a restore quarterly. The git repo alone is not a backup (single remote, public). |
| 8 | **No tailnet segmentation** | Tailscale tailnet has 6+ devices under 2 users; the dashboard is reachable by all | Tailscale ACLs: restrict `tag:server:8080` to your user only. Complements P0-#3. |

## P2 — Medium / structure (done or queued)

- **.gitignore hardening — DONE (this commit):** `.env*`, `*.pem`, `*.key`,
  `*.p12/.pfx`, `id_rsa*`, `*credentials*.json`, `service-account*.json`.
- **Clean local secret residue:** `.remember/today-2026-10-19.done.md` holds the
  app creds (gitignored, but local) — purge after rotation.
- **server.py hardening (code, post-audit):** add `X-Content-Type-Options`,
  `X-Frame-Options: DENY`, `Cache-Control` on the login page; basic rate-limit
  on `/login` (per-IP delay after failures). Small, additive — queue after the
  current audit lands to avoid merge churn.
- **Dependency hygiene:** dashboards vendor third-party JS/fonts — pin versions,
  review on upgrade; Python envs should have a committed
  `requirements.lock` (hash-pinned) per sub-project. `requirements.txt` at root
  is currently a comment (stdlib-only server) — fine, but state it per sub-project.
- **Log rotation:** `deploy/dashboard.log` is tiny today (watchdog restarts
  truncate it), but add `logrotate`/`maxsize` guard if the server ever logs
  per-request lines.
- **Runbook:** keep `docs/change-notes-*.md` going; add a short
  `docs/security.md` with the rotation/backup/restore procedures once P0/P1 land.

## What was verified as healthy

- No DB connection strings or API keys anywhere in `Lims-data-retrived/`,
  `datatobeexport/`, or the sub-project scripts (recovery was file-based).
- `~/.ssh` contains no private keys; nothing under it is committed.
- No `.env`/key material found in git history (common patterns checked).
- Builders never write into live `cleaned/` dirs; sudo is not used by any script
  (cron watchdog runs unprivileged).
- Watchdog verified working: dashboard auto-restarted 2026-11-05 21:34 after its
  process died — cron launcher did its job.

## Decision log (owner sign-off needed)

1. Repo: private vs. public — **recommend private now**, scrub history after.
2. Rotate app + sudo credentials; confirm no reuse on other systems.
3. Re-enable dashboard sign-in or restrict via Tailscale ACLs (or both).
4. Approve ufw + SSH key-only plan; schedule a maintenance window (5 min).
5. Choose backup target (second disk / NAS / offsite).
