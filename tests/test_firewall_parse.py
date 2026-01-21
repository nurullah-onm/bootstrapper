import json

from bootstrapper.modules.firewall import (
    _parse_default_policies,
    _parse_ufw_rules,
    _ports_from_rules,
    _snapshot_ufw_active,
)
from bootstrapper.snapshot import MANIFEST_VERSION, SnapshotManager
from tests.fakes import FakeSSHClient


def test_parse_ufw_defaults_and_rules() -> None:
    status = """Status: active
Logging: on (low)
Default: deny (incoming), allow (outgoing), disabled (routed)
"""
    assert _snapshot_ufw_active(status)
    defaults = _parse_default_policies(status)
    assert defaults == ("deny", "allow", "disabled")

    rules_text = """ufw allow 22/tcp
ufw allow from 203.0.113.10 to any port 9100 proto tcp
"""
    rules = _parse_ufw_rules(rules_text)
    ports = _ports_from_rules(rules)
    assert 22 in ports
    assert 9100 in ports


def test_validate_snapshot_respects_manifest() -> None:
    ssh = FakeSSHClient()
    snapshot_id = "20240101-000000"
    base_path = "/var/backups/bootstrapper"
    snapshot_dir = f"{base_path}/{snapshot_id}"
    ssh.dirs.add(snapshot_dir)

    manifest = {
        "manifest_version": MANIFEST_VERSION,
        "entries": {
            "etc/ssh/sshd_config": {"present": True, "kind": "file"},
            "etc/nginx/sites-available": {"present": False, "kind": "dir"},
        },
    }
    ssh.files[f"{snapshot_dir}/manifest.json"] = json.dumps(manifest)
    ssh.files[f"{snapshot_dir}/etc/ssh/sshd_config"] = "test"

    snapshot = SnapshotManager(
        ssh=ssh,
        base_path=base_path,
        snapshot_id=snapshot_id,
        create=False,
    )
    missing = snapshot.validate_snapshot(["etc/ssh/sshd_config", "etc/nginx/sites-available"])
    assert missing == []
