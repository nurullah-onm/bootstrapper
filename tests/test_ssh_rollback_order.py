import logging

from bootstrapper.config import AppConfig
from bootstrapper.context import Context
from bootstrapper.modules.ssh_hardening import SSHHardeningModule
from tests.fakes import FakeSSHClient


class FakeSnapshot:
    def restore_file(self, path: str) -> bool:
        return True


def test_ssh_rollback_runs_sshd_t_before_restart() -> None:
    ssh = FakeSSHClient()
    cfg = AppConfig()
    ctx = Context(config=cfg, host="127.0.0.1", ssh=ssh, logger=logging.getLogger("test"))
    ctx.snapshot = FakeSnapshot()

    module = SSHHardeningModule()
    module.rollback(ctx, "snap")

    commands = ssh.commands
    sshd_index = commands.index("sudo sshd -t")
    restart_index = commands.index("sudo systemctl restart ssh")
    assert sshd_index < restart_index
