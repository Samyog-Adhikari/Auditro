# OPERATIONS: Running the Gate 24/7

Version 0.2 | Used by: `TRD.md`, `ARCHITECTURE.md`

## 1. Targets

| Item | Target |
|------|--------|
| Availability (intake and processing) | 99.5 percent monthly (about 3.6 hours downtime a month at most) |
| Recovery time after server loss | 4 hours or less with documented restore |
| Data loss window (RPO) | 24 hours (nightly backup), hourly later if WAL archiving is added |
| Intake to first reply, 10 pages, 95th percentile | 5 minutes or less |
| Alert response during working hours | 15 minutes. Outside hours: next business hour unless severity 1 |

## 2. Why work is not lost during downtime

Intake is **pull-based and persisted**:

- Email stays in the mailbox until processed (IMAP, tracked by UID and Message-ID).
- Drive changes are read from a stored page token, so polling resumes exactly where it stopped.
- Tickets and tasks are in PostgreSQL. Celery tasks are re-queued on worker restart (`acks_late`).

So an outage delays replies but does not lose submissions. After recovery the backlog drains in order, newest-urgent first if configured.

## 3. Process supervision

| Component | Restart policy | Health check |
|-----------|----------------|--------------|
| web (Gunicorn) | Docker `restart: unless-stopped` | `/health` (process up), `/ready` (DB, Redis, queues) |
| worker (mail, drive, rules, notify queues) | Same | Celery ping, heartbeat key in Redis |
| ocr-worker | Same, memory-limited | Celery ping, task time limits |
| beat | Same, single instance | Last scheduled run time |
| postgres, redis | Same | `pg_isready`, `redis-cli ping` |
| clamav | Same | Signature freshness |
| proxy | Same | HTTPS check |

The Docker daemon is enabled at boot. The BIOS is set to power on automatically after power returns (AC power recovery = on). A full cold start brings every service up without a human.

## 4. Monitoring and alerts

- **Heartbeat (dead-man switch):** every 5 minutes the worker pings an external uptime check (for example a self-hosted Uptime Kuma on a different machine, or a free hosted heartbeat). If pings stop, someone is alerted even if the server is fully down.
- Alert channels: email to admins plus one instant channel (Telegram bot, Viber or SMS gateway) for severity 1.
- Alerts: no successful mail poll for 10 minutes, no Drive poll for 10 minutes, queue depth or age above threshold, OCR task failure rate, disk above 80 percent, memory pressure, backup failed or older than 26 hours, certificate expiring in 14 days, Google service account key expiring in 30 days, mailbox password rejected, ClamAV signatures older than 3 days.
- Daily digest email: tickets by state, errors, oldest open ticket, OCR average time, Drive and mail poll health.
- Internal status banner on the dashboard when Drive, mail or OCR is degraded.

## 5. Severity levels

| Level | Example | Response |
|-------|---------|----------|
| Sev 1 | Server down, nothing processing, data at risk | Immediate, any hour |
| Sev 2 | OCR or Drive down, email still works | Within 1 hour in working hours |
| Sev 3 | Single ticket stuck in Error | Next working day |

## 6. Resource isolation

- OCR is CPU heavy and must not starve the web app. Separate container with CPU and memory limits and fewer workers than cores.
- Backfill and large batch jobs run on a low-priority queue and pause when the live `ocr` queue has waiting items.
- Per-ticket and per-file limits (pages, size, time) stop one bad file from blocking others.

## 7. Safe deploys and maintenance

- Graceful worker shutdown: stop taking new tasks, finish current, then restart (Celery warm shutdown).
- Deploy outside peak hours when possible. Intake keeps working because it is pull-based.
- Migrations are backward-compatible for one release (add before remove) so web and worker can briefly run different versions.
- OS and image updates monthly, security patches within 7 days. Reboot windows announced to staff.
- Rollback: previous image tag plus database backup point.

## 8. Power and network (Nepal-specific)

- Online UPS sized for server, router and switch with at least 30 minutes runtime, with automatic safe shutdown through NUT or the vendor tool. Generator or inverter backup where the office has one.
- Two internet providers (for example fibre from different companies) with automatic failover on the router. Test failover monthly.
- Static or dynamic DNS and VPN (WireGuard or Tailscale) so staff and admins can reach the dashboard from outside the office.
- NTP time sync, because tokens and Drive APIs fail with wrong clocks.
- If the office is closed or the building loses power for a long time, the optional **warm standby** below applies.

## 9. Optional warm standby

A second small server (another office or a rented VPS in a data centre) that receives replicated backups and can be started from the same Docker Compose files. Not required for launch. Recommended before the Gate becomes critical to billing deadlines. Data protection rules apply to any rented host.

## 10. Backups and recovery

- Nightly `pg_dump` and file volume snapshot with `restic` (encrypted) to a second disk. Weekly encrypted copy off-site.
- Keep 14 daily, 8 weekly, 12 monthly.
- Restore drill every quarter: restore to a clean machine, run the smoke test, record the time taken.
- Because Drive is the source of truth for documents, restoring the Gate means restoring the database and configuration. Files are re-fetched from Drive by ID.

## 11. Security operations

- Access only through LAN or VPN. Dashboard sign-in with Google and role checks.
- Secrets in Docker secrets and Vaultwarden. Rotation calendar: service account key yearly, mailbox password yearly, database password yearly.
- Weekly `pip-audit` and image scan. ClamAV signatures updated daily.
- Quarterly access review: users, roles, Drive group membership, service account folder list.

## 12. Runbooks (to write during M8)

1. Server will not boot or Docker not running.
2. Mail poll failing (authentication, quota, provider outage).
3. Drive poll failing (key expired, delegation revoked, quota).
4. OCR queue stuck or slow.
5. Ticket stuck in Error: inspect, fix, requeue.
6. Disk full.
7. Restore from backup to a new machine.
8. Rotate the service account key.
9. Staff offboarding.
10. Power outage and recovery checklist.

## 13. Capacity planning

Starting hardware for about 20 users and up to 500 submissions a day: 8 cores, 16 GB RAM, 512 GB NVMe, second disk for backups, online UPS. Revisit after the OCR spike measures real seconds per page and pilot volume.

## 14. Responsibilities

| Role | Duty |
|------|------|
| System administrator | Server, backups, patches, secrets, runbooks |
| Backup administrator | A second named person who can restore and rotate keys |
| Senior owner | Rules, parameters, history calibration |
| Partner | Accepts risk, approves access model and retention |
