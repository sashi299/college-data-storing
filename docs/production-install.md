# Production install — college lab PC on the LAN (pilot mode)

Real student data stays on ONE college lab PC. Streamlit binds to
`127.0.0.1:8501` only; Caddy terminates HTTPS for the lab subnet.
No public hosting, no tokens, no demo passwords anywhere in production.

## For the IT person (step by step)

1. **Prerequisites:** Windows PC in a locked lab room, Python 3.12,
   Administrator rights, Caddy (`winget install CaddyServer.Caddy` or the
   college-approved installer). Keep the project folder off shared drives.
2. **Install:** right-click `install_production.bat` → *Run as administrator*.
   It creates `.venv`, installs pinned `requirements.txt`, creates `data\`
   (Administrators/SYSTEM only), makes an empty pilot DB, registers
   Task Scheduler jobs, then prompts pilot users.
   - **Auto-start choice: Task Scheduler, not NSSM.** Native Windows (no
     extra binary to download/audit), runs at startup as SYSTEM, visible in
     Task Scheduler to college IT. The same mechanism runs backups.
   - Each pilot user gets an installer-set temporary password only to hand
     over; first login forces a password change (PBKDF2, min 8 chars, no
     defaults, no demo usernames — the production guard refuses them).
3. **HTTPS:** copy `deploy\Caddyfile.example` to `deploy\Caddyfile`
   (set the campus host name), start Caddy. `tls internal` = Caddy internal
   CA; trust that CA on lab PCs, or swap in college CA cert paths.
4. **Firewall:** `scripts\configure_firewall_lab.ps1 -LabSubnet 192.168.x.0/24`
   (your lab CIDR). Opens TCP 443 from that subnet only, Domain/Private
   profile. Port 8501 is never opened — Streamlit is localhost-only.
5. **IQAC settings:** with the values IQAC confirmed in writing, run
   `set APP_MODE=pilot` then `python scripts\confirm_settings_iqac.py`.
   This records source + confirmer + date in the DB.
6. **Verify:** `set APP_MODE=pilot& set PRODUCTION=1& python -m app_check`
   must pass (disk ≥1 GB free, backup ≤48 h, guard clean).
7. **Start:** `run_production.bat` (or the `AITAM Dashboard` scheduled task).
   Browse to `https://<campus-host>/` from a lab PC.

## Backups, restore test, logs

- Daily 18:00 `AITAM Daily Backup` → `scripts\backup_pilot.py`
  (`data\backups\pilot_*.db` + xlsx). Weekly Sunday 19:00
  `AITAM Weekly Restore Test` restores the newest backup to a disposable
  DB and checks integrity; result appended to `logs\restore-test.log`
  (timestamps/results only — no personal data).
- Copy `data\backups\` to a second college-approved location.
- **Upgrade:** `scripts\upgrade_production.ps1 -SourcePath <new folder>`
  (stops app, snapshots data, copies code only, re-checks).
  **Rollback:** `scripts\rollback_production.ps1 -SnapshotPath <snapshot>`.

## Production guard — refuses to start when

- `APP_MODE` is demo while pilot data files exist (wrong-mode risk);
- any demo username / demo credential shape exists in pilot users or DB;
- settings are not IQAC-confirmed or lack source/confirmer/date;
- Streamlit would bind non-localhost without the HTTPS proxy
  (localhost binding without proxy = warning only).

## Go-live gate checklist (all must be true before real data)

- [ ] Written institutional permission for this PC + scope (course/department)
- [ ] Reconcile matches on one real faculty sheet (values checked by hand)
- [ ] Settings confirmed by IQAC and recorded (`confirm_settings_iqac.py`)
- [ ] Backup created AND restore test passed (`logs\restore-test.log`)
- [ ] Access list approved (named pilot users, roles, departments)
- [ ] Data deletion date set and recorded with IQAC
- [ ] `python -m app_check` passes with `APP_MODE=pilot PRODUCTION=1`
- [ ] Firewall rule limited to the lab subnet; 8501 unreachable from LAN

## NOT TESTED

- `install_production.bat`, Caddy HTTPS, Task Scheduler registration,
  firewall/upgrade/rollback scripts: written for Windows 11 / Python 3.12
  but NOT executed end-to-end in this environment (no admin/Caddy here).
  Test on a spare lab PC first. Pytest + `app_check` results are in the
  handover report.
