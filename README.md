# bootstrapper

CLI Server Bootstrapper for Ubuntu (20.04/22.04/24.04). Idempotent, secure defaults, and rollback-ready.

## Why Python + Paramiko
Python 3.11 + Paramiko keeps distribution simple and works well for SSH/SFTP workflows while keeping the CLI portable across environments without requiring a build toolchain.

## Quickstart

```bash
pip install -e .
bootstrapper init
bootstrapper plan --config config.yaml --host 203.0.113.10 --user root --key ~/.ssh/id_rsa
bootstrapper apply --config config.yaml --host 203.0.113.10 --user root --key ~/.ssh/id_rsa
bootstrapper status --config config.yaml --host 203.0.113.10 --user deploy --key ~/.ssh/id_rsa --port 2222
bootstrapper doctor --config config.yaml --host 203.0.113.10 --user deploy --key ~/.ssh/id_rsa --port 2222
bootstrapper rollback --config config.yaml --host 203.0.113.10 --to 20260121-231500 --force
```

## Commands
- `bootstrapper init` Generate `config.yaml` in the current directory.
- `bootstrapper plan` Connect and list planned changes (dry-run).
- `bootstrapper apply` Apply changes and write a report on the server.
- `bootstrapper status` Show module status and missing steps.
- `bootstrapper rollback` Restore from a snapshot (requires `--force`).
- `bootstrapper modules` List modules.
- `bootstrapper doctor` Run connectivity and safety checks.
- `bootstrapper version` Print version.

## Modules
- `core` apt update/upgrade, timezone/NTP, base packages
- `users` admin user, authorized_keys, sudoers
- `ssh_hardening` sshd_config hardening, port change
- `firewall` UFW defaults and allowlist
- `fail2ban` SSH jail
- `docker` optional Docker Engine
- `nginx_ssl` optional Nginx + Certbot
- `monitoring` optional node_exporter

## Config
See `examples/config.yaml` or run `bootstrapper init`.

CLI overrides: `--user`, `--port`, `--key`, `--password`, `--sudo-password`, `--timeout`,
`--command-timeout`, `--retries`, `--retry-backoff` override `connection` values in YAML.

## Security Notes
- Root login and password auth are disabled by default.
- SSH port changes are applied with UFW allowances first.
- Root hardening is blocked if admin user key is missing.
- Backups are stored under `/var/backups/bootstrapper/<snapshot_id>`.

## Rollback
`bootstrapper rollback --to <snapshot_id> --force` restores the server to the pre-apply snapshot as closely as possible:
- SSH: restore `sshd_config`, validate `sshd -t`, restart (last step to avoid lockout)
- Firewall: restore default policies and rules from snapshot, revert enable/disable state
- Users: remove bootstrapper-created users only, restore sudoers and authorized_keys
- Fail2ban: restore jail.local, service enable/disable state
- Docker: stop service, remove admin from docker group (no uninstall)
- Nginx: restore sites-available/enabled, restart (certs preserved)
- System: restore hostname/timezone and remove swapfile if it was not present
- Packages: report packages installed since snapshot (no uninstall)
- Rollback report: `/var/log/bootstrapper/rollback-<snapshot_id>.json`

## Snapshot Contents
Each apply creates `/var/backups/bootstrapper/<snapshot_id>` with:
- sshd_config, ufw status/rules, /etc/passwd, /etc/group, sudoers.d
- fail2ban jail.local, nginx sites-available/enabled (if present)
- hostname, timezone, enabled systemd services, installed apt packages, swap state
- manifest: `manifest.json` with version and per-entry hashes

## Troubleshooting
- **SSH lockout**: Ensure the admin public key is correct and reachable before disabling root.
- **UFW issues**: Confirm SSH port is in `firewall.allow_tcp` and applied.
- **sshd -t failures**: Fix invalid lines in `/etc/ssh/sshd_config`, then re-run apply.
- **Snapshot validation**: Check `manifest.json` for missing entries or hash mismatches.

## Demo Output

## Screenshot
![Bootstrapper CLI](fotoraf.png)

Plan example:
```text
Bootstrapper Plan
Module         Actions
core           install packages: curl, wget, git, ca-certificates, ufw, fail2ban
users          create admin user deploy; add admin authorized_keys; configure sudoers
ssh_hardening  set PermitRootLogin; set PasswordAuthentication; set PubkeyAuthentication
firewall       enable ufw; allow tcp ports: 22, 80, 443
fail2ban       configure jail.local; enable fail2ban
```

Apply example:
```text
Apply completed.
Snapshot ID: 20260121-231500
Report: /var/log/bootstrapper/report-20260121-231500.json
Server ready. Changes applied:
- core: apt update
- core: installed packages: curl, wget, git, ca-certificates, ufw, fail2ban
- users: created user deploy
- users: installed authorized_keys
- users: configured sudoers
- ssh_hardening: PermitRootLogin no
- firewall: enabled ufw
- fail2ban: wrote jail.local
```

Idempotency example (second apply):
```text
Bootstrapper Plan
Module         Actions
core           no changes
users          no changes
ssh_hardening  no changes
firewall       no changes
fail2ban       no changes
```

## Staging Verification Checklist
- `bootstrapper init` and review `config.yaml`.
- `bootstrapper doctor` verifies SSH, sudo, disk, ufw, sshd -t.
- `bootstrapper plan` shows the intended changes.
- `bootstrapper apply` on staging.
- `bootstrapper status` shows OK/MISSING/DRIFT per module.
- Inspect `/var/backups/bootstrapper/<snapshot_id>/manifest.json`.
- `bootstrapper rollback --force` and verify SSH access remains.

## Development

```bash
pip install -e .[dev]
ruff check .
pytest
```

## Versioning
- Semantic Versioning; breaking changes bump the minor version until 1.0.
- See `CHANGELOG.md` for release notes.

## Contributing
See `CONTRIBUTING.md`.
