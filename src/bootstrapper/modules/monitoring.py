import shlex
from typing import Dict, List

from bootstrapper.context import Context
from bootstrapper.modules.base import Module

NODE_EXPORTER_VERSION = "1.7.0"
NODE_EXPORTER_PORT = 9100


class MonitoringModule(Module):
    name = "monitoring"

    def enabled(self, ctx: Context) -> bool:
        return ctx.config.monitoring.enable

    def check(self, ctx: Context) -> Dict:
        installed = _command_exists(ctx, "node_exporter")
        active = _service_active(ctx, "node_exporter")
        return {"installed": installed, "active": active}

    def plan(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        if not check_data["installed"]:
            actions.append("install node_exporter")
        if not check_data["active"]:
            actions.append("enable node_exporter service")
        return actions

    def apply(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        if not check_data["installed"]:
            _install_node_exporter(ctx)
            actions.append("installed node_exporter")
        if not check_data["active"]:
            ctx.ssh.run("systemctl enable --now node_exporter", sudo=True)
            actions.append("enabled node_exporter")
        for ip in ctx.config.monitoring.allowlist_ips:
            ctx.ssh.run(
                f"ufw allow from {shlex.quote(ip)} to any port {NODE_EXPORTER_PORT} proto tcp",
                sudo=True,
                check=False,
            )
        return actions

    def rollback(self, ctx: Context, snapshot_id: str) -> List[str]:
        return []

    def rollback_safe(self, ctx: Context, snapshot_id: str) -> bool:
        return True


def _install_node_exporter(ctx: Context) -> None:
    tar_name = f"node_exporter-{NODE_EXPORTER_VERSION}.linux-amd64.tar.gz"
    url = f"https://github.com/prometheus/node_exporter/releases/download/v{NODE_EXPORTER_VERSION}/{tar_name}"
    ctx.ssh.run(
        "useradd --no-create-home --shell /usr/sbin/nologin nodeexp",
        sudo=True,
        check=False,
    )
    ctx.ssh.run(f"curl -sSL -o /tmp/{tar_name} {shlex.quote(url)}", sudo=True)
    ctx.ssh.run(f"tar -xzf /tmp/{tar_name} -C /tmp", sudo=True)
    move_cmd = (
        f"mv /tmp/node_exporter-{NODE_EXPORTER_VERSION}.linux-amd64/node_exporter "
        "/usr/local/bin/node_exporter"
    )
    ctx.ssh.run(move_cmd, sudo=True)
    ctx.ssh.run("chown nodeexp:nodeexp /usr/local/bin/node_exporter", sudo=True)
    ctx.ssh.write("/etc/systemd/system/node_exporter.service", _service_file(), mode="0644")
    ctx.ssh.run("systemctl daemon-reload", sudo=True)


def _service_file() -> str:
    return (
        "[Unit]\n"
        "Description=Node Exporter\n"
        "After=network-online.target\n\n"
        "[Service]\n"
        "User=nodeexp\n"
        "Group=nodeexp\n"
        "Type=simple\n"
        "ExecStart=/usr/local/bin/node_exporter\n\n"
        "[Install]\n"
        "WantedBy=multi-user.target\n"
    )


def _command_exists(ctx: Context, cmd: str) -> bool:
    result = ctx.ssh.run(f"command -v {shlex.quote(cmd)}", sudo=True, check=False)
    return result.exit_code == 0


def _service_active(ctx: Context, service: str) -> bool:
    result = ctx.ssh.run(f"systemctl is-active {service}", sudo=True, check=False)
    return result.exit_code == 0 and result.stdout.strip() == "active"
