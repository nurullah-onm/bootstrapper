import shlex
from pathlib import Path
from typing import Dict, List

from bootstrapper.context import Context
from bootstrapper.exceptions import SnapshotError
from bootstrapper.modules.base import Module


class UsersModule(Module):
    name = "users"

    def enabled(self, ctx: Context) -> bool:
        return ctx.config.users.create_admin_user

    def check(self, ctx: Context) -> Dict:
        username = ctx.config.users.admin_username
        user_exists = _user_exists(ctx, username)
        pubkey_present = False
        if user_exists:
            pubkey_present = _authorized_key_present(ctx, username, _load_pubkey(ctx))
        sudoers_ok = _sudoers_present(ctx, username)
        return {
            "user_exists": user_exists,
            "pubkey_present": pubkey_present,
            "sudoers_ok": sudoers_ok,
        }

    def plan(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        if not check_data["user_exists"]:
            actions.append(f"create admin user {ctx.config.users.admin_username}")
        if check_data["user_exists"] and not check_data["pubkey_present"]:
            actions.append("add admin authorized_keys")
        if not check_data["sudoers_ok"]:
            actions.append("configure sudoers")
        return actions

    def apply(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        username = ctx.config.users.admin_username

        if not check_data["user_exists"]:
            ctx.ssh.run(f"useradd -m -s /bin/bash {shlex.quote(username)}", sudo=True)
            ctx.snapshot.backup_text(f"users_created/{username}", "created")
            actions.append(f"created user {username}")

        pubkey = _load_pubkey(ctx)
        if pubkey and not _authorized_key_present(ctx, username, pubkey):
            _ensure_authorized_key(ctx, username, pubkey)
            actions.append("installed authorized_keys")

        if not _sudoers_present(ctx, username):
            _write_sudoers(ctx, username, ctx.config.users.passwordless_sudo)
            actions.append("configured sudoers")

        return actions

    def rollback(self, ctx: Context, snapshot_id: str) -> List[str]:
        actions: List[str] = []
        username = ctx.config.users.admin_username
        snapshot_users = _snapshot_users(ctx)
        user_in_snapshot = username in snapshot_users
        marker = f"{ctx.config.global_.snapshot_path}/{snapshot_id}/users_created/{username}"
        if ctx.ssh.exists(marker) and not user_in_snapshot:
            ctx.ssh.run(f"userdel -r {shlex.quote(username)}", sudo=True, check=False)
            actions.append(f"removed user {username}")
        if ctx.snapshot.restore_dir("/etc/sudoers.d"):
            actions.append("restored sudoers.d")
        if user_in_snapshot:
            auth_keys = f"{_home_dir(ctx, username)}/.ssh/authorized_keys"
            if ctx.snapshot.entry_present(auth_keys.lstrip("/")):
                if ctx.snapshot.restore_file(auth_keys):
                    actions.append("restored authorized_keys")
            else:
                if ctx.ssh.exists(auth_keys):
                    ctx.ssh.run(f"rm -f {shlex.quote(auth_keys)}", sudo=True, check=False)
                    actions.append("removed authorized_keys (absent in snapshot)")
        return actions

    def rollback_safe(self, ctx: Context, snapshot_id: str) -> bool:
        required = ["etc/passwd", "etc/group", "etc/sudoers.d"]
        try:
            return not ctx.snapshot.validate_snapshot(required)
        except SnapshotError:
            return False


def _user_exists(ctx: Context, username: str) -> bool:
    result = ctx.ssh.run(f"id -u {shlex.quote(username)}", sudo=True, check=False)
    return result.exit_code == 0


def _home_dir(ctx: Context, username: str) -> str:
    if username == "root":
        return "/root"
    return f"/home/{username}"


def _authorized_key_present(ctx: Context, username: str, pubkey: str) -> bool:
    if not pubkey:
        return False
    path = f"{_home_dir(ctx, username)}/.ssh/authorized_keys"
    content = ctx.ssh.read(path)
    return pubkey.strip() in content


def _ensure_authorized_key(ctx: Context, username: str, pubkey: str) -> None:
    home = _home_dir(ctx, username)
    ssh_dir = f"{home}/.ssh"
    auth_keys = f"{ssh_dir}/authorized_keys"
    ctx.ssh.run(f"mkdir -p {shlex.quote(ssh_dir)}", sudo=True)
    existing = ctx.ssh.read(auth_keys)
    if pubkey.strip() not in existing:
        content = (existing.rstrip("\n") + "\n" + pubkey.strip() + "\n").lstrip("\n")
        ctx.ssh.write(auth_keys, content, mode="0600", owner=f"{username}:{username}")
    ctx.ssh.run(f"chmod 700 {shlex.quote(ssh_dir)}", sudo=True)
    chown_cmd = (
        f"chown -R {shlex.quote(username)}:{shlex.quote(username)} "
        f"{shlex.quote(ssh_dir)}"
    )
    ctx.ssh.run(chown_cmd, sudo=True)


def _sudoers_present(ctx: Context, username: str) -> bool:
    path = f"/etc/sudoers.d/{username}"
    if not ctx.ssh.exists(path):
        return False
    content = ctx.ssh.read(path).strip()
    return content != ""


def _write_sudoers(ctx: Context, username: str, passwordless: bool) -> None:
    path = f"/etc/sudoers.d/{username}"
    rule = "NOPASSWD:" if passwordless else ""
    content = f"{username} ALL=(ALL) {rule}ALL\n"
    ctx.snapshot.backup_file(path)
    ctx.ssh.write(path, content, mode="0440")


def _load_pubkey(ctx: Context) -> str:
    key_path = Path(ctx.config.users.admin_pubkey_path)
    if not key_path.exists():
        raise FileNotFoundError(f"admin_pubkey_path not found: {key_path}")
    return key_path.read_text(encoding="utf-8").strip()


def _snapshot_users(ctx: Context) -> set[str]:
    content = ctx.snapshot.read_snapshot_file("/etc/passwd")
    users = set()
    for line in content.splitlines():
        if not line or line.startswith("#"):
            continue
        name = line.split(":", 1)[0]
        if name:
            users.add(name)
    return users
