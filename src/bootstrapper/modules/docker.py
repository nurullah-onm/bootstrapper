import shlex
from typing import Dict, List

from bootstrapper.context import Context
from bootstrapper.exceptions import SnapshotError
from bootstrapper.modules.base import Module


class DockerModule(Module):
    name = "docker"

    def enabled(self, ctx: Context) -> bool:
        return ctx.config.docker.enable

    def check(self, ctx: Context) -> Dict:
        installed = _command_exists(ctx, "docker")
        return {"installed": installed}

    def plan(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        if not check_data["installed"]:
            actions.append("install docker engine")
        return actions

    def apply(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        if check_data["installed"]:
            return actions
        ctx.ssh.run("apt-get update", sudo=True)
        ctx.ssh.run("apt-get install -y ca-certificates curl gnupg", sudo=True)
        ctx.ssh.run("install -m 0755 -d /etc/apt/keyrings", sudo=True)
        gpg_cmd = (
            "curl -fsSL https://download.docker.com/linux/ubuntu/gpg "
            "| gpg --dearmor -o /etc/apt/keyrings/docker.gpg"
        )
        ctx.ssh.run(gpg_cmd, sudo=True)
        ctx.ssh.run("chmod a+r /etc/apt/keyrings/docker.gpg", sudo=True)
        repo_cmd = (
            "echo \"deb [arch=$(dpkg --print-architecture) "
            "signed-by=/etc/apt/keyrings/docker.gpg] "
            "https://download.docker.com/linux/ubuntu "
            "$(. /etc/os-release && echo $VERSION_CODENAME) stable\" "
            "| tee /etc/apt/sources.list.d/docker.list > /dev/null"
        )
        ctx.ssh.run(repo_cmd, sudo=True)
        ctx.ssh.run("apt-get update", sudo=True)
        install_cmd = (
            "apt-get install -y docker-ce docker-ce-cli containerd.io "
            "docker-buildx-plugin docker-compose-plugin"
        )
        ctx.ssh.run(install_cmd, sudo=True)
        actions.append("installed docker")
        admin = ctx.config.users.admin_username
        if admin:
            ctx.ssh.run(f"usermod -aG docker {shlex.quote(admin)}", sudo=True, check=False)
            actions.append(f"added {admin} to docker group")
        return actions

    def rollback(self, ctx: Context, snapshot_id: str) -> List[str]:
        actions: List[str] = []
        if _command_exists(ctx, "docker"):
            ctx.ssh.run("systemctl stop docker", sudo=True, check=False)
            actions.append("stopped docker service")
        admin = ctx.config.users.admin_username
        if admin and _user_added_to_docker(ctx, admin):
            ctx.ssh.run(f"gpasswd -d {shlex.quote(admin)} docker", sudo=True, check=False)
            actions.append(f"removed {admin} from docker group")
        return actions

    def rollback_safe(self, ctx: Context, snapshot_id: str) -> bool:
        required = ["etc/group"]
        try:
            return not ctx.snapshot.validate_snapshot(required)
        except SnapshotError:
            return False


def _command_exists(ctx: Context, cmd: str) -> bool:
    result = ctx.ssh.run(f"command -v {shlex.quote(cmd)}", sudo=True, check=False)
    return result.exit_code == 0


def _user_added_to_docker(ctx: Context, username: str) -> bool:
    snapshot_group = ctx.snapshot.read_snapshot_file("/etc/group")
    for line in snapshot_group.splitlines():
        if line.startswith("docker:"):
            parts = line.split(":")
            if len(parts) >= 4 and username in parts[3].split(","):
                return False
    current_group = ctx.ssh.read("/etc/group")
    for line in current_group.splitlines():
        if line.startswith("docker:"):
            parts = line.split(":")
            if len(parts) >= 4 and username in parts[3].split(","):
                return True
    return False
