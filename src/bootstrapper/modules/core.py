import shlex
from typing import Dict, List

from bootstrapper.context import Context
from bootstrapper.exceptions import SnapshotError
from bootstrapper.modules.base import Module


class CoreModule(Module):
    name = "core"

    def check(self, ctx: Context) -> Dict:
        packages = _required_packages(ctx)
        pkg_status = {pkg: _package_installed(ctx, pkg) for pkg in packages}
        hostname = _get_hostname(ctx)
        timezone = _get_timezone(ctx)
        ntp_enabled = _get_ntp(ctx)
        swap_active = _swap_active(ctx)
        return {
            "packages": pkg_status,
            "hostname": hostname,
            "timezone": timezone,
            "ntp": ntp_enabled,
            "swap_active": swap_active,
        }

    def plan(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        missing = [pkg for pkg, ok in check_data["packages"].items() if not ok]
        if missing:
            actions.append(f"install packages: {', '.join(missing)}")
        desired_hostname = ctx.config.global_.hostname
        if desired_hostname and check_data["hostname"] != desired_hostname:
            actions.append(f"set hostname to {desired_hostname}")
        if check_data["timezone"] != ctx.config.global_.timezone:
            actions.append(f"set timezone to {ctx.config.global_.timezone}")
        if not check_data["ntp"]:
            actions.append("enable NTP")
        if ctx.config.global_.apt_upgrade:
            actions.append("apt upgrade")
        if ctx.config.extras.swap_gb > 0 and not check_data["swap_active"]:
            actions.append(f"create swapfile ({ctx.config.extras.swap_gb}G)")
        return actions

    def apply(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        missing = [pkg for pkg, ok in check_data["packages"].items() if not ok]
        if missing or ctx.config.global_.apt_upgrade:
            ctx.ssh.run("apt-get update", sudo=True)
            actions.append("apt update")
        if missing:
            pkgs = " ".join(shlex.quote(pkg) for pkg in missing)
            ctx.ssh.run(f"apt-get install -y {pkgs}", sudo=True)
            actions.append(f"installed packages: {', '.join(missing)}")
        if ctx.config.global_.apt_upgrade:
            ctx.ssh.run("apt-get upgrade -y", sudo=True)
            actions.append("apt upgrade")
        desired_hostname = ctx.config.global_.hostname
        if desired_hostname and check_data["hostname"] != desired_hostname:
            ctx.ssh.run(f"hostnamectl set-hostname {shlex.quote(desired_hostname)}", sudo=True)
            actions.append(f"set hostname to {desired_hostname}")
        if check_data["timezone"] != ctx.config.global_.timezone:
            tz = shlex.quote(ctx.config.global_.timezone)
            ctx.ssh.run(f"timedatectl set-timezone {tz}", sudo=True)
            actions.append(f"set timezone to {ctx.config.global_.timezone}")
        if not check_data["ntp"]:
            ctx.ssh.run("timedatectl set-ntp true", sudo=True)
            actions.append("enabled NTP")
        if ctx.config.extras.swap_gb > 0 and not check_data["swap_active"]:
            _create_swap(ctx, ctx.config.extras.swap_gb)
            actions.append(f"created swapfile ({ctx.config.extras.swap_gb}G)")
        if ctx.config.extras.unattended_upgrades:
            ctx.ssh.run("systemctl enable --now unattended-upgrades", sudo=True, check=False)
        return actions

    def rollback(self, ctx: Context, snapshot_id: str) -> List[str]:
        actions: List[str] = []
        snapshot_hostname = ctx.snapshot.read_text("system/hostname.txt").strip()
        if snapshot_hostname and ctx.snapshot.entry_present("system/hostname.txt"):
            ctx.ssh.run(f"hostnamectl set-hostname {shlex.quote(snapshot_hostname)}", sudo=True)
            actions.append(f"restored hostname to {snapshot_hostname}")
        snapshot_timezone = ctx.snapshot.read_text("system/timezone.txt").strip()
        if snapshot_timezone and ctx.snapshot.entry_present("system/timezone.txt"):
            ctx.ssh.run(f"timedatectl set-timezone {shlex.quote(snapshot_timezone)}", sudo=True)
            actions.append(f"restored timezone to {snapshot_timezone}")

        current_swap = _swap_active(ctx)
        snapshot_swap = "/swapfile" in ctx.snapshot.read_text("system/swapon.txt")
        if current_swap and not snapshot_swap:
            ctx.ssh.run("swapoff /swapfile", sudo=True, check=False)
            ctx.ssh.run("sed -i.bak '/^\\/swapfile/d' /etc/fstab", sudo=True, check=False)
            ctx.ssh.run("rm -f /swapfile", sudo=True, check=False)
            actions.append("removed swapfile")

        installed_before = _parse_apt_list(ctx.snapshot.read_text("system/apt-installed.txt"))
        installed_now = _parse_apt_list(
            ctx.ssh.run("apt list --installed", sudo=True, check=False).stdout
        )
        if installed_before and installed_now:
            added = sorted(installed_now - installed_before)
            if added:
                preview = ", ".join(added[:20])
                suffix = "..." if len(added) > 20 else ""
                actions.append(f"packages installed since snapshot: {preview}{suffix}")
        return actions

    def rollback_safe(self, ctx: Context, snapshot_id: str) -> bool:
        try:
            return not ctx.snapshot.validate_snapshot()
        except SnapshotError:
            return False


def _required_packages(ctx: Context) -> List[str]:
    packages = ["curl", "wget", "git", "ca-certificates", "ufw", "fail2ban"]
    if ctx.config.extras.unattended_upgrades:
        packages.append("unattended-upgrades")
    return packages


def _package_installed(ctx: Context, pkg: str) -> bool:
    result = ctx.ssh.run(f"dpkg -s {shlex.quote(pkg)}", sudo=True, check=False)
    return result.exit_code == 0


def _get_timezone(ctx: Context) -> str:
    result = ctx.ssh.run("timedatectl show -p Timezone --value", sudo=True, check=False)
    return result.stdout.strip() if result.exit_code == 0 else ""


def _get_hostname(ctx: Context) -> str:
    result = ctx.ssh.run("hostnamectl --static", sudo=True, check=False)
    if result.exit_code != 0:
        result = ctx.ssh.run("hostname", sudo=False, check=False)
    return result.stdout.strip()


def _get_ntp(ctx: Context) -> bool:
    result = ctx.ssh.run("timedatectl show -p NTP --value", sudo=True, check=False)
    if result.exit_code != 0:
        return False
    return result.stdout.strip().lower() == "yes"


def _swap_active(ctx: Context) -> bool:
    result = ctx.ssh.run("swapon --show=NAME --noheadings", sudo=True, check=False)
    return "/swapfile" in result.stdout


def _create_swap(ctx: Context, size_gb: int) -> None:
    ctx.ssh.run(f"fallocate -l {size_gb}G /swapfile", sudo=True)
    ctx.ssh.run("chmod 600 /swapfile", sudo=True)
    ctx.ssh.run("mkswap /swapfile", sudo=True)
    ctx.ssh.run("swapon /swapfile", sudo=True)
    cmd = "grep -q '^/swapfile' /etc/fstab || echo '/swapfile none swap sw 0 0' >> /etc/fstab"
    ctx.ssh.run(cmd, sudo=True)


def _parse_apt_list(text: str) -> set[str]:
    packages: set[str] = set()
    for line in text.splitlines():
        if not line or line.startswith("Listing"):
            continue
        if "/" in line:
            name = line.split("/", 1)[0].strip()
            if name:
                packages.add(name)
    return packages
