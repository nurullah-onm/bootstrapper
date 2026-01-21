import logging
from dataclasses import dataclass, field
from typing import Dict, Optional

from bootstrapper.config import AppConfig
from bootstrapper.report import Report
from bootstrapper.snapshot import SnapshotManager
from bootstrapper.ssh_client import SSHClient


@dataclass
class Context:
    config: AppConfig
    host: str
    ssh: SSHClient
    logger: logging.Logger
    snapshot_id: Optional[str] = None
    snapshot: Optional[SnapshotManager] = None
    report: Optional[Report] = None
    rollback_state: Dict[str, object] = field(default_factory=dict)
