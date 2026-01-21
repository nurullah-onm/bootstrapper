import logging
from pathlib import Path

from bootstrapper.config import AppConfig
from bootstrapper.context import Context
from bootstrapper.modules.ssh_hardening import SSHHardeningModule
from bootstrapper.modules.users import UsersModule
from tests.fakes import FakeSSHClient


def test_users_plan_missing_user(tmp_path: Path) -> None:
    pubkey = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA test@example"
    key_path = tmp_path / "deploy.pub"
    key_path.write_text(pubkey, encoding="utf-8")

    cfg = AppConfig()
    cfg.users.admin_pubkey_path = str(key_path)

    ssh = FakeSSHClient()
    logger = logging.getLogger("test")
    ctx = Context(config=cfg, host="127.0.0.1", ssh=ssh, logger=logger)

    module = UsersModule()
    check_data = module.check(ctx)
    plan = module.plan(ctx, check_data)

    assert any("create admin user" in action for action in plan)


def test_ssh_hardening_plan(tmp_path: Path) -> None:
    pubkey = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA test@example"
    key_path = tmp_path / "deploy.pub"
    key_path.write_text(pubkey, encoding="utf-8")

    cfg = AppConfig()
    cfg.users.admin_pubkey_path = str(key_path)
    cfg.ssh.port = 2222
    cfg.ssh.allow_users = ["deploy"]

    ssh = FakeSSHClient()
    ssh.files["/etc/ssh/sshd_config"] = (
        "Port 22\n"
        "PermitRootLogin yes\n"
        "PasswordAuthentication yes\n"
        "PubkeyAuthentication no\n"
    )

    logger = logging.getLogger("test")
    ctx = Context(config=cfg, host="127.0.0.1", ssh=ssh, logger=logger)

    module = SSHHardeningModule()
    check_data = module.check(ctx)
    plan = module.plan(ctx, check_data)

    assert "set PermitRootLogin" in plan
    assert "set PasswordAuthentication" in plan
    assert "set PubkeyAuthentication" in plan
    assert "set SSH Port to 2222" in plan
    assert "set AllowUsers" in plan
