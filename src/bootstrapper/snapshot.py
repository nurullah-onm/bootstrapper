import hashlib
import json
import os
import shlex
import time
from dataclasses import dataclass
from typing import Dict, List, Optional

from bootstrapper.exceptions import SnapshotError
from bootstrapper.ssh_client import SSHClient

MANIFEST_VERSION = 1
MANIFEST_FILE = "manifest.json"

REQUIRED_SNAPSHOT_ITEMS = [
    "etc/ssh/sshd_config",
    "etc/passwd",
    "etc/group",
    "etc/ufw",
    "etc/sudoers.d",
    "etc/fail2ban/jail.local",
    "etc/nginx/sites-available",
    "etc/nginx/sites-enabled",
    "system/hostname.txt",
    "system/timezone.txt",
    "system/enabled-services.txt",
    "system/apt-installed.txt",
    "system/swapon.txt",
    "etc/fstab",
    "ufw/status_verbose.txt",
    "ufw/show_added.txt",
]


@dataclass
class SnapshotManager:
    ssh: SSHClient
    base_path: str
    snapshot_id: str
    create: bool = True

    def __post_init__(self) -> None:
        self.remote_dir = os.path.join(self.base_path, self.snapshot_id)
        if self.create:
            self.ssh.run(f"mkdir -p {shlex.quote(self.remote_dir)}", sudo=True)

    def create_snapshot(self, admin_username: Optional[str] = None) -> None:
        self.ssh.run(f"mkdir -p {shlex.quote(self.remote_dir)}", sudo=True)
        entries: Dict[str, Dict[str, object]] = {}

        def record(path: str, kind: str, present: bool, sha256: Optional[str] = None) -> None:
            entries[path] = {
                "kind": kind,
                "present": bool(present),
                "sha256": sha256,
            }

        def backup_file_record(remote_path: str) -> None:
            dest = self.backup_file(remote_path)
            rel = remote_path.lstrip("/")
            sha = self._hash_remote_file(dest) if dest else None
            record(rel, "file", dest is not None, sha)

        def backup_dir_record(remote_path: str) -> None:
            dest = self.backup_dir(remote_path)
            rel = remote_path.lstrip("/")
            record(rel, "dir", dest is not None)

        backup_file_record("/etc/ssh/sshd_config")
        backup_dir_record("/etc/ufw")
        self._backup_text_with_hash(
            "ufw/status_verbose.txt",
            self._run("ufw status verbose"),
            record,
        )
        self._backup_text_with_hash(
            "ufw/show_added.txt",
            self._run("ufw show added"),
            record,
        )
        backup_file_record("/etc/passwd")
        backup_file_record("/etc/group")
        backup_dir_record("/etc/sudoers.d")
        backup_file_record("/etc/fail2ban/jail.local")
        backup_dir_record("/etc/nginx/sites-available")
        backup_dir_record("/etc/nginx/sites-enabled")
        backup_file_record("/etc/hostname")
        backup_file_record("/etc/timezone")
        self._backup_text_with_hash(
            "system/hostname.txt",
            self._run("hostname", sudo=False),
            record,
        )
        self._backup_text_with_hash(
            "system/timezone.txt",
            self._run("timedatectl show -p Timezone --value"),
            record,
        )
        self._backup_text_with_hash(
            "system/enabled-services.txt",
            self._run("systemctl list-unit-files --state=enabled --no-legend"),
            record,
        )
        self._backup_text_with_hash(
            "system/apt-installed.txt",
            self._run("apt list --installed"),
            record,
        )
        self._backup_text_with_hash(
            "system/swapon.txt",
            self._run("swapon --show=NAME --noheadings"),
            record,
        )
        backup_file_record("/etc/fstab")
        if admin_username:
            home = "/root" if admin_username == "root" else f"/home/{admin_username}"
            path = f"{home}/.ssh/authorized_keys"
            dest = self.backup_file(path)
            sha = self._hash_remote_file(dest) if dest else None
            record(path.lstrip("/"), "file", dest is not None, sha)

        manifest = {
            "manifest_version": MANIFEST_VERSION,
            "snapshot_id": self.snapshot_id,
            "created_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "entries": entries,
        }
        self._write_manifest(manifest)

    def backup_file(self, remote_path: str) -> Optional[str]:
        if not self.ssh.exists(remote_path):
            return None
        rel = remote_path.lstrip("/")
        dest = os.path.join(self.remote_dir, rel)
        dest_dir = os.path.dirname(dest)
        self.ssh.run(f"mkdir -p {shlex.quote(dest_dir)}", sudo=True)
        self.ssh.run(
            f"cp -a {shlex.quote(remote_path)} {shlex.quote(dest)}",
            sudo=True,
        )
        return dest

    def backup_dir(self, remote_dir: str) -> Optional[str]:
        if not self.ssh.exists(remote_dir):
            return None
        rel = remote_dir.lstrip("/")
        dest = os.path.join(self.remote_dir, rel)
        self.ssh.run(f"mkdir -p {shlex.quote(os.path.dirname(dest))}", sudo=True)
        self.ssh.run(
            f"cp -a {shlex.quote(remote_dir)} {shlex.quote(dest)}",
            sudo=True,
        )
        return dest

    def backup_text(self, name: str, content: str) -> str:
        dest = os.path.join(self.remote_dir, name)
        dest_dir = os.path.dirname(dest)
        if dest_dir:
            self.ssh.run(f"mkdir -p {shlex.quote(dest_dir)}", sudo=True)
        self.ssh.write(dest, content, mode="0644")
        return dest

    def restore_file(self, remote_path: str) -> bool:
        rel = remote_path.lstrip("/")
        src = os.path.join(self.remote_dir, rel)
        if not self.ssh.exists(src):
            return False
        self.ssh.run(f"cp -a {shlex.quote(src)} {shlex.quote(remote_path)}", sudo=True)
        return True

    def restore_dir(self, remote_dir: str) -> bool:
        rel = remote_dir.lstrip("/")
        src = os.path.join(self.remote_dir, rel)
        if not self.ssh.exists(src):
            return False
        self.ssh.run(f"cp -a {shlex.quote(src)} {shlex.quote(remote_dir)}", sudo=True)
        return True

    def restore_text(self, name: str, remote_path: str) -> bool:
        content = self.read_text(name)
        if not content:
            return False
        self.ssh.write(remote_path, content, mode="0644")
        return True

    def read_text(self, name: str) -> str:
        path = os.path.join(self.remote_dir, name)
        return self.ssh.read(path)

    def read_snapshot_file(self, remote_path: str) -> str:
        rel = remote_path.lstrip("/")
        path = os.path.join(self.remote_dir, rel)
        return self.ssh.read(path)

    def list_snapshots(self) -> List[str]:
        result = self.ssh.run(f"ls -1 {shlex.quote(self.base_path)}", sudo=True, check=False)
        if result.exit_code != 0:
            return []
        return [line.strip() for line in result.stdout.splitlines() if line.strip()]

    def validate_snapshot(
        self,
        required: Optional[List[str]] = None,
        verify_hashes: bool = False,
    ) -> List[str]:
        required_items = required or REQUIRED_SNAPSHOT_ITEMS
        manifest = self._load_manifest()
        if not manifest:
            raise SnapshotError("manifest.json missing or invalid")
        if manifest.get("manifest_version") != MANIFEST_VERSION:
            raise SnapshotError("unsupported manifest version")
        entries = manifest.get("entries", {})
        missing = []
        for item in required_items:
            entry = entries.get(item)
            if not entry:
                missing.append(item)
                continue
            if not entry.get("present", True):
                continue
            path = os.path.join(self.remote_dir, item)
            if not self.ssh.exists(path):
                missing.append(item)
                continue
            if verify_hashes and entry.get("sha256"):
                current_hash = self._hash_remote_file(path)
                if current_hash != entry.get("sha256"):
                    missing.append(f"hash:{item}")
        return missing

    def entry_present(self, item: str) -> bool:
        manifest = self._load_manifest()
        if not manifest:
            return True
        entry = manifest.get("entries", {}).get(item)
        if entry is None:
            return True
        return bool(entry.get("present", True))

    def describe_restore_plan(self) -> List[str]:
        manifest = self._load_manifest()
        if not manifest:
            return []
        entries = manifest.get("entries", {})
        lines = []
        for key, meta in sorted(entries.items()):
            present = meta.get("present", True)
            kind = meta.get("kind", "file")
            if present:
                lines.append(f"restore {kind}: {key}")
            else:
                lines.append(f"skip {kind}: {key} (absent in snapshot)")
        return lines

    def rollback_file(self, remote_path: str) -> bool:
        return self.restore_file(remote_path)

    def rollback_dir(self, remote_dir: str) -> bool:
        return self.restore_dir(remote_dir)

    def _run(self, cmd: str, sudo: bool = True) -> str:
        result = self.ssh.run(cmd, sudo=sudo, check=False)
        return result.stdout or ""

    def _backup_text_with_hash(
        self,
        name: str,
        content: str,
        record,
    ) -> None:
        self.backup_text(name, content)
        sha256 = hashlib.sha256(content.encode("utf-8", errors="ignore")).hexdigest()
        record(name, "text", True, sha256)

    def _hash_remote_file(self, path: Optional[str]) -> Optional[str]:
        if not path:
            return None
        result = self.ssh.run(f"sha256sum {shlex.quote(path)}", sudo=True, check=False)
        if result.exit_code != 0:
            return None
        return result.stdout.split()[0] if result.stdout else None

    def _write_manifest(self, manifest: Dict[str, object]) -> None:
        content = json.dumps(manifest, indent=2, sort_keys=True)
        self.backup_text(MANIFEST_FILE, content)

    def _load_manifest(self) -> Dict[str, object]:
        raw = self.read_text(MANIFEST_FILE)
        if not raw:
            return {}
        try:
            data = json.loads(raw)
        except json.JSONDecodeError:
            return {}
        if isinstance(data, dict):
            return data
        return {}


def make_snapshot_id() -> str:
    return time.strftime("%Y%m%d-%H%M%S")
