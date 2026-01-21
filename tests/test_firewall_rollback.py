import logging

from bootstrapper.config import AppConfig
from bootstrapper.context import Context
from bootstrapper.modules.firewall import FirewallModule
from bootstrapper.snapshot import SnapshotManager
from tests.fakes import FakeSSHClient


def test_firewall_rollback_restores_rules_and_defaults() -> None:
    ssh = FakeSSHClient()
    snapshot_id = "snap1"
    base = "/var/backups/bootstrapper"
    snapshot_dir = f"{base}/{snapshot_id}"
    ssh.dirs.add(snapshot_dir)

    status = """Status: active
Logging: on (low)
Default: deny (incoming), allow (outgoing), disabled (routed)
"""
    ssh.files[f"{snapshot_dir}/ufw/status_verbose.txt"] = status
    ssh.files[f"{snapshot_dir}/ufw/show_added.txt"] = "ufw allow 22/tcp\nufw allow 443/tcp\n"

    cfg = AppConfig()
    ctx = Context(config=cfg, host="127.0.0.1", ssh=ssh, logger=logging.getLogger("test"))
    ctx.snapshot = SnapshotManager(ssh=ssh, base_path=base, snapshot_id=snapshot_id, create=False)

    module = FirewallModule()
    module.rollback(ctx, snapshot_id)

    commands = ssh.commands
    assert "sudo ufw --force reset" in commands
    assert "sudo ufw default deny incoming" in commands
    assert "sudo ufw default allow outgoing" in commands
    assert "sudo ufw allow 22/tcp" in commands
    assert "sudo ufw allow 443/tcp" in commands
    assert "sudo ufw --force enable" in commands
    assert "sudo ufw reload" in commands
