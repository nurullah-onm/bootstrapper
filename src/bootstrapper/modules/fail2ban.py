from typing import Dict, List

from bootstrapper.context import Context
from bootstrapper.exceptions import SnapshotError
from bootstrapper.modules.base import Module

JAIL_LOCAL = """[DEFAULT]
bantime = 1h
findtime = 10m
maxretry = 5

[sshd]
enabled = true
"""


class Fail2BanModule(Module):
    name = "fail2ban"

    def enabled(self, ctx: Context) -> bool:
        return ctx.config.fail2ban.enable

    def check(self, ctx: Context) -> Dict:
        active = _service_active(ctx, "fail2ban")
        content = ctx.ssh.read("/etc/fail2ban/jail.local")
        sshd_enabled = "[sshd]" in content and "enabled = true" in content
        return {"active": active, "sshd_enabled": sshd_enabled}

    def plan(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        if not check_data["sshd_enabled"]:
            actions.append("configure jail.local")
        if not check_data["active"]:
            actions.append("enable fail2ban")
        return actions

    def apply(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        if not check_data["sshd_enabled"]:
            ctx.snapshot.backup_file("/etc/fail2ban/jail.local")
            ctx.ssh.write("/etc/fail2ban/jail.local", JAIL_LOCAL, mode="0644")
            actions.append("wrote jail.local")
        if not check_data["active"]:
            ctx.ssh.run("systemctl enable --now fail2ban", sudo=True)
            actions.append("enabled fail2ban")
        ctx.ssh.run("systemctl restart fail2ban", sudo=True, check=False)
        return actions

    def rollback(self, ctx: Context, snapshot_id: str) -> List[str]:
        actions: List[str] = []
        if ctx.snapshot.entry_present("etc/fail2ban/jail.local"):
            if ctx.snapshot.restore_file("/etc/fail2ban/jail.local"):
                ctx.ssh.run("systemctl restart fail2ban", sudo=True, check=False)
                actions.append("restored jail.local")
        else:
            if ctx.ssh.exists("/etc/fail2ban/jail.local"):
                ctx.ssh.run("rm -f /etc/fail2ban/jail.local", sudo=True, check=False)
                actions.append("removed jail.local (absent in snapshot)")

        if _service_enabled_in_snapshot(ctx, "fail2ban"):
            ctx.ssh.run("systemctl enable --now fail2ban", sudo=True, check=False)
            actions.append("enabled fail2ban (snapshot state)")
        else:
            ctx.ssh.run("systemctl disable --now fail2ban", sudo=True, check=False)
            actions.append("disabled fail2ban (snapshot state)")
        return actions

    def rollback_safe(self, ctx: Context, snapshot_id: str) -> bool:
        required = ["etc/fail2ban/jail.local", "system/enabled-services.txt"]
        try:
            return not ctx.snapshot.validate_snapshot(required)
        except SnapshotError:
            return False


def _service_active(ctx: Context, service: str) -> bool:
    result = ctx.ssh.run(f"systemctl is-active {service}", sudo=True, check=False)
    return result.exit_code == 0 and result.stdout.strip() == "active"


def _service_enabled_in_snapshot(ctx: Context, service: str) -> bool:
    text = ctx.snapshot.read_text("system/enabled-services.txt")
    for line in text.splitlines():
        if not line:
            continue
        name = line.split()[0]
        if name == f"{service}.service":
            return True
    return False
