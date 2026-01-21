from dataclasses import dataclass, field
from typing import Dict, List

from bootstrapper.modules.base import Module
from bootstrapper.modules.core import CoreModule
from bootstrapper.modules.docker import DockerModule
from bootstrapper.modules.fail2ban import Fail2BanModule
from bootstrapper.modules.firewall import FirewallModule
from bootstrapper.modules.monitoring import MonitoringModule
from bootstrapper.modules.nginx_ssl import NginxSSLModule
from bootstrapper.modules.ssh_hardening import SSHHardeningModule
from bootstrapper.modules.users import UsersModule


@dataclass(frozen=True)
class ModuleSpec:
    name: str
    module: Module
    dependencies: List[str] = field(default_factory=list)
    stage: str = "core"


APPLY_ORDER = [
    "core",
    "users",
    "ssh_hardening",
    "firewall",
    "fail2ban",
    "docker",
    "nginx_ssl",
    "monitoring",
]

ROLLBACK_ORDER = [
    "firewall",
    "users",
    "fail2ban",
    "docker",
    "nginx_ssl",
    "monitoring",
    "core",
    "ssh_hardening",
]


def registry() -> Dict[str, ModuleSpec]:
    specs = [
        ModuleSpec("core", CoreModule(), stage="core"),
        ModuleSpec("users", UsersModule(), dependencies=["core"], stage="security"),
        ModuleSpec("ssh_hardening", SSHHardeningModule(), dependencies=["users"], stage="security"),
        ModuleSpec("firewall", FirewallModule(), dependencies=["ssh_hardening"], stage="security"),
        ModuleSpec("fail2ban", Fail2BanModule(), dependencies=["firewall"], stage="security"),
        ModuleSpec("docker", DockerModule(), dependencies=["core"], stage="optional"),
        ModuleSpec("nginx_ssl", NginxSSLModule(), dependencies=["core"], stage="optional"),
        ModuleSpec("monitoring", MonitoringModule(), dependencies=["core"], stage="optional"),
    ]
    return {spec.name: spec for spec in specs}


def ordered_specs(order: List[str]) -> List[ModuleSpec]:
    reg = registry()
    return [reg[name] for name in order if name in reg]
