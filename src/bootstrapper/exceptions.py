from dataclasses import dataclass
from typing import Optional


class BootstrapperError(Exception):
    """Base class for bootstrapper errors."""


@dataclass
class SSHConnectError(BootstrapperError):
    host: str
    message: str
    original: Optional[Exception] = None

    def __str__(self) -> str:
        return f"SSH connect failed to {self.host}: {self.message}"


@dataclass
class SSHCommandError(BootstrapperError):
    command: str
    exit_code: Optional[int] = None
    stdout: str = ""
    stderr: str = ""
    message: str = ""

    def __str__(self) -> str:
        details = self.message or "command failed"
        code = "unknown" if self.exit_code is None else str(self.exit_code)
        return f"{details} (exit {code}): {self.command}"


@dataclass
class SSHFileError(BootstrapperError):
    path: str
    message: str

    def __str__(self) -> str:
        return f"file error for {self.path}: {self.message}"


class SnapshotError(BootstrapperError):
    pass


class ConfigError(BootstrapperError):
    pass
