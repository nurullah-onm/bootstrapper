import hashlib
import os
from dataclasses import dataclass, field
from typing import Dict, List, Set

from bootstrapper.ssh_client import Completed


@dataclass
class FakeSSHClient:
    files: Dict[str, str] = field(default_factory=dict)
    dirs: Set[str] = field(default_factory=set)
    users: Set[str] = field(default_factory=set)
    groups: Dict[str, Set[str]] = field(default_factory=dict)
    services_enabled: Set[str] = field(default_factory=set)
    services_active: Set[str] = field(default_factory=set)
    ufw_active: bool = False
    ufw_defaults: Dict[str, str] = field(
        default_factory=lambda: {"incoming": "deny", "outgoing": "allow"}
    )
    ufw_rules: List[str] = field(default_factory=list)
    installed_packages: Set[str] = field(default_factory=set)
    commands: List[str] = field(default_factory=list)

    def run(self, cmd: str, sudo: bool = False, check: bool = True) -> Completed:
        full_cmd = cmd
        if sudo:
            full_cmd = f"sudo {cmd}"
        self.commands.append(full_cmd)

        cmd = cmd.strip()
        if cmd.startswith("id -u "):
            username = cmd.split(" ", 2)[-1]
            if username in self.users:
                return Completed(0, "1000", "")
            return Completed(1, "", "")

        if cmd.startswith("useradd "):
            username = cmd.split(" ")[-1]
            self.users.add(username)
            self.dirs.add(f"/home/{username}")
            return Completed(0, "", "")

        if cmd.startswith("userdel "):
            username = cmd.split(" ")[-1]
            self.users.discard(username)
            return Completed(0, "", "")

        if cmd.startswith("usermod -aG "):
            parts = cmd.split()
            group = parts[2]
            user = parts[3]
            self.groups.setdefault(group, set()).add(user)
            return Completed(0, "", "")

        if cmd.startswith("gpasswd -d "):
            parts = cmd.split()
            user = parts[2]
            group = parts[3]
            if group in self.groups:
                self.groups[group].discard(user)
            return Completed(0, "", "")

        if cmd.startswith("mkdir -p "):
            path = cmd[len("mkdir -p ") :]
            self.dirs.add(path)
            return Completed(0, "", "")

        if cmd.startswith("cp -a "):
            parts = cmd.split()
            if len(parts) >= 3:
                src = parts[-2]
                dest = parts[-1]
                if src in self.files:
                    self.files[dest] = self.files[src]
                if src in self.dirs:
                    self.dirs.add(dest)
            return Completed(0, "", "")

        if cmd.startswith("test -e "):
            path = cmd[len("test -e ") :]
            exists = path in self.files or path in self.dirs
            return Completed(0 if exists else 1, "", "")

        if cmd.startswith("cat "):
            path = cmd[len("cat ") :]
            return Completed(0, self.files.get(path, ""), "")

        if cmd.startswith("sha256sum "):
            path = cmd[len("sha256sum ") :]
            content = self.files.get(path, "")
            digest = hashlib.sha256(content.encode("utf-8")).hexdigest()
            return Completed(0, f"{digest}  {path}\n", "")

        if cmd == "hostname":
            return Completed(0, "fake-host\n", "")

        if cmd.startswith("timedatectl show -p Timezone"):
            return Completed(0, "UTC\n", "")

        if cmd.startswith("swapon --show=NAME"):
            return Completed(0, "", "")

        if cmd == "sshd -t":
            return Completed(0, "", "")

        if cmd == "ufw status":
            return Completed(0, self._ufw_status(), "")

        if cmd == "ufw status verbose":
            return Completed(0, self._ufw_status(verbose=True), "")

        if cmd == "ufw show added":
            output = "\n".join(f"ufw {rule}" for rule in self.ufw_rules)
            return Completed(0, output + ("\n" if output else ""), "")

        if cmd.startswith("ufw allow "):
            rule = cmd[len("ufw ") :]
            self.ufw_rules.append(rule)
            return Completed(0, "", "")

        if cmd.startswith("ufw default "):
            parts = cmd.split()
            if len(parts) >= 4:
                policy = parts[2]
                direction = parts[3]
                self.ufw_defaults[direction] = policy
            return Completed(0, "", "")

        if cmd == "ufw --force reset":
            self.ufw_rules = []
            self.ufw_defaults = {"incoming": "deny", "outgoing": "allow"}
            return Completed(0, "", "")

        if cmd in {"ufw --force enable", "ufw enable"}:
            self.ufw_active = True
            return Completed(0, "", "")

        if cmd == "ufw disable":
            self.ufw_active = False
            return Completed(0, "", "")

        if cmd.startswith("systemctl is-active "):
            service = cmd.split()[2]
            active = service in self.services_active
            return Completed(0 if active else 3, "active\n" if active else "inactive\n", "")

        if cmd.startswith("systemctl enable --now "):
            service = cmd.split()[3]
            self.services_enabled.add(service)
            self.services_active.add(service)
            return Completed(0, "", "")

        if cmd.startswith("systemctl disable --now "):
            service = cmd.split()[3]
            self.services_enabled.discard(service)
            self.services_active.discard(service)
            return Completed(0, "", "")

        if cmd.startswith("systemctl list-unit-files --state=enabled"):
            output = "\n".join(f"{svc}.service enabled" for svc in sorted(self.services_enabled))
            return Completed(0, output + ("\n" if output else ""), "")

        if cmd == "apt list --installed":
            output = "\n".join(f"{pkg}/now" for pkg in sorted(self.installed_packages))
            return Completed(0, "Listing...\n" + output + ("\n" if output else ""), "")

        return Completed(0, "", "")

    def read(self, path: str) -> str:
        return self.files.get(path, "")

    def write(
        self,
        path: str,
        content: str,
        mode: str | None = None,
        owner: str | None = None,
    ) -> None:
        self.files[path] = content
        self.dirs.add(os.path.dirname(path) or "/")

    def exists(self, path: str) -> bool:
        return path in self.files or path in self.dirs

    def put(self, local_path: str, remote_path: str) -> None:
        self.files[remote_path] = f"copied-from:{local_path}"

    def get(self, remote_path: str, local_path: str) -> None:
        return None

    def _ufw_status(self, verbose: bool = False) -> str:
        status_line = "Status: active" if self.ufw_active else "Status: inactive"
        if not verbose:
            return status_line + "\n"
        incoming = self.ufw_defaults.get("incoming", "deny")
        outgoing = self.ufw_defaults.get("outgoing", "allow")
        routed = self.ufw_defaults.get("routed")
        defaults = f"Default: {incoming} (incoming), {outgoing} (outgoing)"
        if routed:
            defaults += f", {routed} (routed)"
        return "\n".join([status_line, "Logging: on (low)", defaults]) + "\n"
