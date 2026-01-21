import logging

from bootstrapper.config import AppConfig
from bootstrapper.context import Context
from bootstrapper.modules.users import UsersModule
from bootstrapper.snapshot import SnapshotManager
from tests.fakes import FakeSSHClient


def _setup_snapshot(ssh: FakeSSHClient, snapshot_id: str, passwd: str) -> SnapshotManager:
    base = "/var/backups/bootstrapper"
    snapshot_dir = f"{base}/{snapshot_id}"
    ssh.dirs.add(snapshot_dir)
    ssh.files[f"{snapshot_dir}/etc/passwd"] = passwd
    return SnapshotManager(ssh=ssh, base_path=base, snapshot_id=snapshot_id, create=False)


def test_users_rollback_does_not_delete_existing_user() -> None:
    ssh = FakeSSHClient()
    ssh.users.update({"root", "deploy"})

    cfg = AppConfig()
    cfg.users.admin_username = "deploy"
    ctx = Context(config=cfg, host="127.0.0.1", ssh=ssh, logger=logging.getLogger("test"))
    ctx.snapshot = _setup_snapshot(
        ssh,
        "snap1",
        "root:x:0:0:root:/root:/bin/bash\ndeploy:x:1000:1000::/home/deploy:/bin/bash\n",
    )

    marker = f"{cfg.global_.snapshot_path}/snap1/users_created/deploy"
    ssh.files[marker] = "created"

    module = UsersModule()
    actions = module.rollback(ctx, "snap1")

    assert "removed user deploy" not in actions
    assert all("userdel" not in cmd for cmd in ssh.commands)


def test_users_rollback_deletes_bootstrapper_user() -> None:
    ssh = FakeSSHClient()
    ssh.users.update({"root", "deploy"})

    cfg = AppConfig()
    cfg.users.admin_username = "deploy"
    ctx = Context(config=cfg, host="127.0.0.1", ssh=ssh, logger=logging.getLogger("test"))
    ctx.snapshot = _setup_snapshot(
        ssh,
        "snap2",
        "root:x:0:0:root:/root:/bin/bash\n",
    )

    marker = f"{cfg.global_.snapshot_path}/snap2/users_created/deploy"
    ssh.files[marker] = "created"

    module = UsersModule()
    actions = module.rollback(ctx, "snap2")

    assert "removed user deploy" in actions
    assert any("userdel" in cmd for cmd in ssh.commands)
