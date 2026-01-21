import re
from typing import Dict, List, Set

from bootstrapper.context import Context
from bootstrapper.exceptions import SnapshotError
from bootstrapper.modules.base import Module


class FirewallModule(Module):
    name = "firewall"

    def enabled(self, ctx: Context) -> bool:
        return ctx.config.firewall.enable

    def check(self, ctx: Context) -> Dict:
        status = ctx.ssh.run("ufw status", sudo=True, check=False).stdout
        active = "Status: active" in status
        allowed_tcp = _parse_allowed_ports(status, "tcp")
        allowed_udp = _parse_allowed_ports(status, "udp")
        desired_tcp = _desired_tcp(ctx)
        desired_udp = set(ctx.config.firewall.allow_udp)
        extra_tcp = sorted(allowed_tcp - desired_tcp)
        extra_udp = sorted(allowed_udp - desired_udp)
        return {
            "active": active,
            "allowed_tcp": allowed_tcp,
            "allowed_udp": allowed_udp,
            "extra_tcp": extra_tcp,
            "extra_udp": extra_udp,
        }

    def plan(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        if not check_data["active"]:
            actions.append("enable ufw")
        desired_tcp = _desired_tcp(ctx)
        desired_udp = set(ctx.config.firewall.allow_udp)
        missing_tcp = sorted(desired_tcp - check_data["allowed_tcp"])
        missing_udp = sorted(desired_udp - check_data["allowed_udp"])
        if missing_tcp:
            actions.append(f"allow tcp ports: {', '.join(str(p) for p in missing_tcp)}")
        if missing_udp:
            actions.append(f"allow udp ports: {', '.join(str(p) for p in missing_udp)}")
        if ctx.config.firewall.custom_rules:
            actions.append("apply custom ufw rules")
        return actions

    def drift(self, ctx: Context, check_data: Dict) -> bool:
        return bool(check_data.get("extra_tcp") or check_data.get("extra_udp"))

    def apply(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        ctx.snapshot.backup_dir("/etc/ufw")
        if not check_data["active"]:
            ctx.ssh.run("ufw --force enable", sudo=True)
            actions.append("enabled ufw")
        ctx.ssh.run("ufw default deny incoming", sudo=True)
        ctx.ssh.run("ufw default allow outgoing", sudo=True)

        desired_tcp = _desired_tcp(ctx)
        missing_tcp = sorted(desired_tcp - check_data["allowed_tcp"])
        for port in missing_tcp:
            ctx.ssh.run(f"ufw allow {port}/tcp", sudo=True)
            actions.append(f"allowed tcp {port}")

        desired_udp = set(ctx.config.firewall.allow_udp)
        missing_udp = sorted(desired_udp - check_data["allowed_udp"])
        for port in missing_udp:
            ctx.ssh.run(f"ufw allow {port}/udp", sudo=True)
            actions.append(f"allowed udp {port}")

        for rule in ctx.config.firewall.custom_rules:
            ctx.ssh.run(f"ufw {rule}", sudo=True)
            actions.append(f"custom rule: {rule}")

        ctx.ssh.run("ufw reload", sudo=True)
        return actions

    def rollback(self, ctx: Context, snapshot_id: str) -> List[str]:
        actions: List[str] = []
        status_text = ctx.snapshot.read_text("ufw/status_verbose.txt")
        rules_text = ctx.snapshot.read_text("ufw/show_added.txt")
        if not status_text and ctx.snapshot.restore_dir("/etc/ufw"):
            ctx.ssh.run("ufw reload", sudo=True, check=False)
            actions.append("restored ufw config from snapshot")
            return actions

        active = _snapshot_ufw_active(status_text)
        defaults = _parse_default_policies(status_text)
        rules = _parse_ufw_rules(rules_text)
        snapshot_allow_tcp = _ports_from_rules(rules)

        ctx.ssh.run("ufw --force reset", sudo=True, check=False)
        current_port = ctx.config.connection.port
        temp_ports: List[int] = []
        if current_port and current_port not in snapshot_allow_tcp:
            ctx.ssh.run(f"ufw allow {current_port}/tcp", sudo=True, check=False)
            temp_ports.append(current_port)
            actions.append(f"temporary allow {current_port}/tcp")

        if defaults:
            incoming, outgoing, routed = defaults
            ctx.ssh.run(f"ufw default {incoming} incoming", sudo=True, check=False)
            ctx.ssh.run(f"ufw default {outgoing} outgoing", sudo=True, check=False)
            if routed:
                ctx.ssh.run(f"ufw default {routed} routed", sudo=True, check=False)

        for rule in rules:
            ctx.ssh.run(f"ufw {rule}", sudo=True, check=False)
            actions.append(f"restored rule: {rule}")

        if active:
            ctx.ssh.run("ufw --force enable", sudo=True, check=False)
            actions.append("ufw enabled")
        else:
            ctx.ssh.run("ufw disable", sudo=True, check=False)
            actions.append("ufw disabled")

        ctx.ssh.run("ufw reload", sudo=True, check=False)
        ctx.rollback_state["temp_ufw_ports"] = temp_ports
        ctx.rollback_state["snapshot_allow_tcp"] = snapshot_allow_tcp
        return actions

    def rollback_safe(self, ctx: Context, snapshot_id: str) -> bool:
        required = ["ufw/status_verbose.txt", "ufw/show_added.txt"]
        try:
            return not ctx.snapshot.validate_snapshot(required)
        except SnapshotError:
            return False


def _desired_tcp(ctx: Context) -> Set[int]:
    desired = set(ctx.config.firewall.allow_tcp)
    desired.add(ctx.config.ssh.port)
    return desired


def _parse_allowed_ports(status: str, proto: str) -> Set[int]:
    ports: Set[int] = set()
    for line in status.splitlines():
        match = re.match(r"^(\S+)\s+ALLOW", line.strip())
        if not match:
            continue
        rule = match.group(1)
        if "/" in rule:
            port_str, rule_proto = rule.split("/", 1)
            if rule_proto != proto:
                continue
            if port_str.isdigit():
                ports.add(int(port_str))
        elif rule == "OpenSSH" and proto == "tcp":
            ports.add(22)
    return ports


def _snapshot_ufw_active(status: str) -> bool:
    return "Status: active" in status


def _parse_default_policies(status: str) -> tuple[str, str, str | None] | None:
    match = re.search(
        r"Default:\s+(\w+)\s+\(incoming\),\s+(\w+)\s+\(outgoing\)(?:,\s+(\w+)\s+\(routed\))?",
        status,
        re.IGNORECASE,
    )
    if not match:
        return None
    incoming, outgoing, routed = match.group(1), match.group(2), match.group(3)
    return incoming.lower(), outgoing.lower(), routed.lower() if routed else None


def _parse_ufw_rules(text: str) -> List[str]:
    rules: List[str] = []
    for line in text.splitlines():
        line = line.strip()
        if not line or not line.startswith("ufw "):
            continue
        rule = line[len("ufw ") :].strip()
        if rule:
            rules.append(rule)
    return rules


def _ports_from_rules(rules: List[str]) -> Set[int]:
    ports: Set[int] = set()
    for rule in rules:
        match = re.search(r"allow\s+(\d+)(?:/tcp)?", rule)
        if match:
            ports.add(int(match.group(1)))
            continue
        match = re.search(r"port\s+(\d+)", rule)
        if match:
            ports.add(int(match.group(1)))
    return ports
