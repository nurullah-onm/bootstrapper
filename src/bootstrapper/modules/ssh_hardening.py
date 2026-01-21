import os
import re
import shlex
from typing import Dict, List

from bootstrapper.context import Context
from bootstrapper.exceptions import SnapshotError
from bootstrapper.modules.base import Module


class SSHHardeningModule(Module):
    name = "ssh_hardening"

    def check(self, ctx: Context) -> Dict:
        config_text = ctx.ssh.read("/etc/ssh/sshd_config")
        settings = _parse_sshd_config(config_text)
        return {
            "PermitRootLogin": settings.get("PermitRootLogin"),
            "PasswordAuthentication": settings.get("PasswordAuthentication"),
            "PubkeyAuthentication": settings.get("PubkeyAuthentication"),
            "Port": settings.get("Port"),
            "AllowUsers": settings.get("AllowUsers"),
        }

    def plan(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        if _needs_root_login_update(ctx, check_data):
            actions.append("set PermitRootLogin")
        if _needs_password_auth_update(ctx, check_data):
            actions.append("set PasswordAuthentication")
        if _needs_pubkey_auth_update(check_data):
            actions.append("set PubkeyAuthentication")
        if _needs_port_update(ctx, check_data):
            actions.append(f"set SSH Port to {ctx.config.ssh.port}")
        if _needs_allow_users_update(ctx, check_data):
            actions.append("set AllowUsers")
        return actions

    def apply(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        if not self.plan(ctx, check_data):
            return actions

        _verify_admin_access(ctx)
        port_change = _needs_port_update(ctx, check_data)
        if port_change and ctx.config.firewall.enable:
            ctx.ssh.run(f"ufw allow {ctx.config.ssh.port}/tcp", sudo=True, check=False)
            actions.append(f"ufw allow {ctx.config.ssh.port}/tcp")

        ctx.snapshot.backup_file("/etc/ssh/sshd_config")
        original = ctx.ssh.read("/etc/ssh/sshd_config")
        updated = original

        if _needs_root_login_update(ctx, check_data):
            value = "no" if ctx.config.ssh.disable_root_login else "yes"
            updated = _set_option(updated, "PermitRootLogin", value)
            actions.append(f"PermitRootLogin {value}")
        if _needs_password_auth_update(ctx, check_data):
            value = "no" if ctx.config.ssh.disable_password_auth else "yes"
            updated = _set_option(updated, "PasswordAuthentication", value)
            actions.append(f"PasswordAuthentication {value}")
        if _needs_pubkey_auth_update(check_data):
            updated = _set_option(updated, "PubkeyAuthentication", "yes")
            actions.append("PubkeyAuthentication yes")
        if port_change:
            updated = _set_option(updated, "Port", str(ctx.config.ssh.port))
            actions.append(f"Port {ctx.config.ssh.port}")
        if _needs_allow_users_update(ctx, check_data):
            allow_users = " ".join(ctx.config.ssh.allow_users)
            updated = _set_option(updated, "AllowUsers", allow_users)
            actions.append("AllowUsers updated")

        if updated != original:
            ctx.ssh.write("/etc/ssh/sshd_config", updated, mode="0644")
            if ctx.report:
                ctx.report.add_changed_file("/etc/ssh/sshd_config")

        ctx.ssh.run("sshd -t", sudo=True)
        ctx.ssh.run("systemctl restart ssh", sudo=True)

        if port_change:
            ctx.ssh.run(f"ss -tln | grep -q ':{ctx.config.ssh.port} '", sudo=True, check=False)

        return actions

    def rollback(self, ctx: Context, snapshot_id: str) -> List[str]:
        actions: List[str] = []
        if ctx.snapshot.restore_file("/etc/ssh/sshd_config"):
            ctx.ssh.run("sshd -t", sudo=True)
            ctx.ssh.run("systemctl restart ssh", sudo=True)
            actions.append("restored sshd_config")
        temp_ports = ctx.rollback_state.get("temp_ufw_ports", [])
        snapshot_ports = ctx.rollback_state.get("snapshot_allow_tcp", set())
        for port in temp_ports:
            if port not in snapshot_ports:
                ctx.ssh.run(f"ufw delete allow {port}/tcp", sudo=True, check=False)
                actions.append(f"removed temporary ufw allow {port}/tcp")
        return actions

    def rollback_safe(self, ctx: Context, snapshot_id: str) -> bool:
        required = ["etc/ssh/sshd_config"]
        try:
            return not ctx.snapshot.validate_snapshot(required)
        except SnapshotError:
            return False


def _parse_sshd_config(text: str) -> Dict[str, str]:
    settings: Dict[str, str] = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split()
        key = parts[0]
        value = " ".join(parts[1:])
        settings[key] = value
    return settings


def _set_option(text: str, key: str, value: str) -> str:
    pattern = re.compile(rf"^\s*#?\s*{re.escape(key)}\s+.*$", re.IGNORECASE)
    lines = text.splitlines()
    replaced = False
    new_lines = []
    for line in lines:
        if pattern.match(line) and not replaced:
            new_lines.append(f"{key} {value}")
            replaced = True
        elif pattern.match(line):
            continue
        else:
            new_lines.append(line)
    if not replaced:
        new_lines.append(f"{key} {value}")
    return "\n".join(new_lines).rstrip("\n") + "\n"


def _needs_root_login_update(ctx: Context, check_data: Dict) -> bool:
    desired = "no" if ctx.config.ssh.disable_root_login else "yes"
    return check_data.get("PermitRootLogin", "") != desired


def _needs_password_auth_update(ctx: Context, check_data: Dict) -> bool:
    desired = "no" if ctx.config.ssh.disable_password_auth else "yes"
    return check_data.get("PasswordAuthentication", "") != desired


def _needs_pubkey_auth_update(check_data: Dict) -> bool:
    return check_data.get("PubkeyAuthentication", "") != "yes"


def _needs_port_update(ctx: Context, check_data: Dict) -> bool:
    current = check_data.get("Port")
    return str(ctx.config.ssh.port) != str(current)


def _needs_allow_users_update(ctx: Context, check_data: Dict) -> bool:
    if not ctx.config.ssh.allow_users:
        return False
    current = check_data.get("AllowUsers", "")
    desired = " ".join(ctx.config.ssh.allow_users)
    return current != desired


def _verify_admin_access(ctx: Context) -> None:
    if not (ctx.config.ssh.disable_root_login or ctx.config.ssh.disable_password_auth):
        return
    username = ctx.config.users.admin_username
    if not username:
        raise RuntimeError("admin user is required before disabling root/password auth")
    result = ctx.ssh.run(f"id -u {shlex.quote(username)}", sudo=True, check=False)
    if result.exit_code != 0:
        raise RuntimeError("admin user does not exist; refusing to harden SSH")
    auth_keys = f"/home/{username}/.ssh/authorized_keys"
    content = ctx.ssh.read(auth_keys)
    pubkey = _read_local_pubkey(ctx)
    if not pubkey:
        raise RuntimeError("admin pubkey not found; refusing to harden SSH")
    if pubkey not in content:
        raise RuntimeError("admin SSH key missing; refusing to harden SSH")


def _read_local_pubkey(ctx: Context) -> str:
    path = ctx.config.users.admin_pubkey_path
    if not path:
        return ""
    local_path = os.path.expanduser(path)
    try:
        with open(local_path, "r", encoding="utf-8") as handle:
            return handle.read().strip()
    except OSError:
        return ""
