import json
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List

from bootstrapper.ssh_client import SSHClient


@dataclass
class Report:
    snapshot_id: str
    host: str
    started_at: float
    kind: str = "apply"
    modules: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    actions: List[str] = field(default_factory=list)
    errors: List[str] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    changed_files: List[str] = field(default_factory=list)
    duration_sec: float = 0.0

    def add_module_actions(self, module_name: str, actions: List[str]) -> None:
        self.modules[module_name] = {
            "actions": actions,
        }
        for action in actions:
            self.actions.append(f"{module_name}: {action}")

    def add_error(self, message: str) -> None:
        self.errors.append(message)

    def add_warning(self, message: str) -> None:
        self.warnings.append(message)

    def add_changed_file(self, path: str) -> None:
        self.changed_files.append(path)

    def finalize(self) -> None:
        self.duration_sec = max(0.0, time.time() - self.started_at)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "kind": self.kind,
            "snapshot_id": self.snapshot_id,
            "host": self.host,
            "started_at": self.started_at,
            "duration_sec": self.duration_sec,
            "modules": self.modules,
            "actions": self.actions,
            "errors": self.errors,
            "warnings": self.warnings,
            "changed_files": self.changed_files,
        }

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), indent=2, sort_keys=True)


def write_remote_report(ssh: SSHClient, report: Report, log_dir: str, prefix: str) -> str:
    report_path = f"{log_dir}/{prefix}-{report.snapshot_id}.json"
    ssh.run(f"mkdir -p {log_dir}", sudo=True)
    ssh.write(report_path, report.to_json(), mode="0644")
    return report_path
