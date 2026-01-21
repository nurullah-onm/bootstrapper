from dataclasses import dataclass
from typing import List

from bootstrapper.context import Context


@dataclass
class DoctorCheck:
    name: str
    status: str
    detail: str


def run_doctor(ctx: Context) -> List[DoctorCheck]:
    checks: List[DoctorCheck] = []
    checks.append(_check_connectivity(ctx))
    checks.append(_check_sudo(ctx))
    checks.append(_check_disk(ctx))
    checks.append(_check_ufw(ctx))
    checks.append(_check_sshd(ctx))
    return checks


def _check_connectivity(ctx: Context) -> DoctorCheck:
    result = ctx.ssh.run("whoami", sudo=False, check=False)
    if result.exit_code == 0:
        return DoctorCheck("connectivity", "OK", f"user={result.stdout.strip()}")
    return DoctorCheck("connectivity", "FAIL", "unable to run whoami")


def _check_sudo(ctx: Context) -> DoctorCheck:
    result = ctx.ssh.run("true", sudo=True, check=False)
    if result.exit_code == 0:
        return DoctorCheck("sudo", "OK", "sudo works")
    return DoctorCheck("sudo", "WARN", "sudo failed (check sudoers or sudo_password)")


def _check_disk(ctx: Context) -> DoctorCheck:
    result = ctx.ssh.run("df -h / | tail -n 1", sudo=False, check=False)
    if result.exit_code == 0 and result.stdout.strip():
        return DoctorCheck("disk", "OK", result.stdout.strip())
    return DoctorCheck("disk", "WARN", "unable to read disk usage")


def _check_ufw(ctx: Context) -> DoctorCheck:
    result = ctx.ssh.run("ufw status", sudo=True, check=False)
    if result.exit_code == 0:
        detail = result.stdout.splitlines()[0] if result.stdout else ""
        return DoctorCheck("ufw", "OK", detail)
    return DoctorCheck("ufw", "WARN", "ufw not available")


def _check_sshd(ctx: Context) -> DoctorCheck:
    result = ctx.ssh.run("sshd -t", sudo=True, check=False)
    if result.exit_code == 0:
        return DoctorCheck("sshd", "OK", "sshd config ok")
    return DoctorCheck("sshd", "WARN", "sshd -t failed")
