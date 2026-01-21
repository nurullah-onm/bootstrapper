# Design

## Architecture Overview
- CLI (Typer) parses config + overrides and orchestrates modules.
- Module registry defines deterministic apply/rollback ordering and dependencies.
- Config (Pydantic v2) validates YAML with cross-field checks and path validation.
- SSH client (Paramiko) provides run/read/write/exists with retries and sudo support.
- Snapshot manager creates remote backups + manifest with hashes.
- Modules implement check/plan/apply/rollback and are run in order.
- Report writer produces JSON reports for apply and rollback.
- Doctor runs safety checks (SSH, sudo, disk, ufw, sshd -t).

## Module Responsibilities
- core: apt update/upgrade, timezone/NTP, base packages, swap
- users: admin user, authorized_keys, sudoers
- ssh_hardening: sshd_config hardening, port change, lockout prevention
- firewall: UFW enable/defaults/allowlist
- fail2ban: jail.local and service activation
- docker: install Docker Engine and group membership
- nginx_ssl: nginx site + optional certbot
- monitoring: node_exporter and firewall allowlist

## Config Schema and Overrides
- YAML config is validated by Pydantic models.
- CLI flags override `connection` values (user/port/key/password/sudo-password/timeouts/retries).
- Paths are expanded (~) and allow_users is normalized to include admin.

## Idempotency and Rollback Strategy
- Each module uses `check()` to detect state and `apply()` only changes gaps.
- Snapshot created before apply at `/var/backups/bootstrapper/<id>`.
- Manifest includes version + per-entry hashes for integrity validation.
- Rollback runs in safe order (firewall -> users -> fail2ban -> docker -> nginx -> monitoring -> core -> ssh).

## Lockout Prevention
- Verify admin user + key before disabling root/password auth.
- If port change is requested, allow the new port in UFW first.
- Validate sshd_config with `sshd -t` before restart.
