import json

from bootstrapper.snapshot import MANIFEST_VERSION, SnapshotManager
from tests.fakes import FakeSSHClient


def test_snapshot_creates_manifest() -> None:
    ssh = FakeSSHClient()
    ssh.files["/etc/ssh/sshd_config"] = "PermitRootLogin yes\n"
    ssh.files["/etc/passwd"] = "root:x:0:0:root:/root:/bin/bash\n"
    ssh.files["/etc/group"] = "root:x:0:\n"
    ssh.files["/etc/fstab"] = ""
    ssh.dirs.update({"/etc/ufw", "/etc/sudoers.d"})

    snapshot = SnapshotManager(ssh=ssh, base_path="/var/backups/bootstrapper", snapshot_id="snap1")
    snapshot.create_snapshot(admin_username="root")

    manifest_raw = ssh.files.get("/var/backups/bootstrapper/snap1/manifest.json")
    assert manifest_raw
    manifest = json.loads(manifest_raw)
    assert manifest["manifest_version"] == MANIFEST_VERSION
    assert "etc/ssh/sshd_config" in manifest["entries"]
