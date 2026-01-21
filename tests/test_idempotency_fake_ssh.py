import logging
from pathlib import Path

from bootstrapper.config import AppConfig
from bootstrapper.context import Context
from bootstrapper.modules.users import UsersModule
from tests.fakes import FakeSSHClient


class FakeSnapshot:
    def backup_text(self, name: str, content: str) -> None:
        return None

    def backup_file(self, path: str) -> None:
        return None

    def rollback_file(self, path: str) -> bool:
        return False


def test_users_module_idempotent(tmp_path: Path) -> None:
    pubkey = "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAA test@example"
    key_path = tmp_path / "deploy.pub"
    key_path.write_text(pubkey, encoding="utf-8")

    cfg = AppConfig()
    cfg.users.admin_pubkey_path = str(key_path)

    ssh = FakeSSHClient()
    logger = logging.getLogger("test")
    ctx = Context(config=cfg, host="127.0.0.1", ssh=ssh, logger=logger)
    ctx.snapshot = FakeSnapshot()

    module = UsersModule()
    check_data = module.check(ctx)
    actions_first = module.apply(ctx, check_data)

    check_again = module.check(ctx)
    actions_second = module.apply(ctx, check_again)

    assert actions_first
    assert actions_second == []
