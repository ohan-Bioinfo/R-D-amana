# Change notes — November 2026

## Dashboard "outage" 2026-11-05 — diagnosis & resolution (no server fault)

**Symptom:** `http://192.168.8.162:8080/` showed `ERR_ADDRESS_UNREACHABLE` from the
user's MacBook on the LAN, while the Tailscale address `http://100.82.89.5:8080/`
worked the whole time.

**Root cause:** transient Tailscale route flap on the Mac — macOS briefly routed
`192.168.8.0/24` into the Tailscale `utun` interface with no delivery path, so
Chrome reported the address as unreachable. Self-healed once Tailscale settled;
Chrome tabs can hold the stale "unreachable" verdict until a hard reload (⌘⇧R)
or restart.

**Evidence gathered (server is a Dell PowerEdge R740xd, eno1 = 192.168.8.162):**
- `server.py` (pid via `ss -tlnp`) healthy on `0.0.0.0:8080`; `200` locally on
  127.0.0.1, the LAN IP, and the Tailscale IP throughout.
- **ufw is INACTIVE** (`sudo ufw status`) — not the blocker; don't blame it first.
  Only iptables rules present are Tailscale's own `ts-input` (accepts tailscale0,
  drops 100.64.0.0/10 sources on non-tailscale ifaces = spoof protection).
- Mac (192.168.8.179) pingable from the server; `route -n get` on the Mac said
  `interface: en0` (correct) once healed; `nc -vz 192.168.8.162 8080` succeeded.
- `sudo tcpdump -i eno1 -n host 192.168.8.179 and tcp port 8080` captured a clean
  SYN/SYN-ACK handshake + full `GET /` → `200 OK` page delivery (~146 KB).
- `/proc/net/tcp` watch during the failure window: zero inbound LAN connections
  (only the working Tailscale flows) — packets never left the Mac.

**Playbook if this recurs:**
1. Server side (60s): `ss -tlnp | grep 8080`, `curl -w '%{http_code}' http://127.0.0.1:8080/`,
   `sudo ufw status` (expect inactive), `sudo iptables -L INPUT -n | head`.
2. Client side: `route -n get 192.168.8.162` (must say `en0`, not `utun`),
   `ping`, `nc -vz -G 5 192.168.8.162 8080`, `curl --max-time 5 http://192.168.8.162:8080/healthz`.
3. Ground truth: `sudo tcpdump -i eno1 -n host <client-lan-ip> and tcp port 8080`
   while the client retries — if no SYN appears, the drop is client-side.
4. Workaround during flaps: use the Tailscale address `http://100.82.89.5:8080`.

**Server layout (unchanged):** `server.py` stdlib HTTP on `0.0.0.0:8080`,
launch watchdog `deploy/start-dashboard.sh` (lab-user crontab, idempotent;
`rnd-dashboard.service` exists but is masked — cron is the launcher), log at
`deploy/dashboard.log`.

## LIMS import workbook (live data → Import-Samples.xlsx shape)

`build_import_excel.py` (repo root) regenerates `Import-Samples-Live.xlsx`
(gitignored on purpose — regenerate, don't commit) from
`microbiology/cleaned/data{2024..2026}` + `chemistry/cleaned/chem_*_{2024..2026}`:
Samples + Sample Tests sheets rebuilt; the 13 template reference/option sheets
copied verbatim. Committed by the audit pass (d76fcb7) which also fixed
year-namespaced Sample Codes, dedupe to one-row-per-sample, date guard, and
added plain-assert tests. Micro Sample Tests contain only failed tests (the live
wide data has no passing-test panel); chem rows carry ND / matching /
not-matching per parameter.
