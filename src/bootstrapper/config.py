import os
from pathlib import Path
from typing import Any, Dict, List, Literal, Optional

import yaml
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from bootstrapper.exceptions import ConfigError


class GlobalConfig(BaseModel):
    project_name: str = "bootstrapper"
    environment: Literal["prod", "stage", "dev"] = "prod"
    hostname: Optional[str] = None
    timezone: str = "Europe/Istanbul"
    log_path: str = "/var/log/bootstrapper/bootstrapper.log"
    snapshot_path: str = "/var/backups/bootstrapper"
    apt_upgrade: bool = True


class ConnectionConfig(BaseModel):
    user: str = "root"
    port: int = 22
    key_path: str = "~/.ssh/id_rsa"
    password: Optional[str] = None
    sudo_password: Optional[str] = None
    timeout_sec: int = 10
    command_timeout_sec: int = 30
    retries: int = 2
    retry_backoff_sec: float = 1.0

    @field_validator("port")
    @classmethod
    def validate_port(cls, value: int) -> int:
        if value < 1 or value > 65535:
            raise ValueError("port must be between 1 and 65535")
        return value

    @field_validator("timeout_sec", "command_timeout_sec", "retries")
    @classmethod
    def validate_positive(cls, value: int) -> int:
        if value < 0:
            raise ValueError("timeouts and retries must be non-negative")
        return value

    @field_validator("retry_backoff_sec")
    @classmethod
    def validate_backoff(cls, value: float) -> float:
        if value < 0:
            raise ValueError("retry_backoff_sec must be non-negative")
        return value


class UsersConfig(BaseModel):
    create_admin_user: bool = True
    admin_username: str = "deploy"
    admin_pubkey_path: str = "./keys/deploy.pub"
    passwordless_sudo: bool = True


class SSHConfig(BaseModel):
    disable_root_login: bool = True
    disable_password_auth: bool = True
    port: int = 22
    allow_users: List[str] = Field(default_factory=list)

    @field_validator("port")
    @classmethod
    def validate_port(cls, value: int) -> int:
        if value < 1 or value > 65535:
            raise ValueError("ssh.port must be between 1 and 65535")
        return value


class FirewallConfig(BaseModel):
    enable: bool = True
    allow_tcp: List[int] = Field(default_factory=lambda: [22, 80, 443])
    allow_udp: List[int] = Field(default_factory=list)
    custom_rules: List[str] = Field(default_factory=list)


class Fail2BanConfig(BaseModel):
    enable: bool = True


class DockerConfig(BaseModel):
    enable: bool = False


class NginxConfig(BaseModel):
    enable: bool = False
    domain: Optional[str] = None
    email: Optional[str] = None


class MonitoringConfig(BaseModel):
    enable: bool = False
    exporter: str = "node_exporter"
    allowlist_ips: List[str] = Field(default_factory=list)


class ExtrasConfig(BaseModel):
    swap_gb: int = 0
    unattended_upgrades: bool = True

    @field_validator("swap_gb")
    @classmethod
    def validate_swap(cls, value: int) -> int:
        if value < 0:
            raise ValueError("swap_gb must be non-negative")
        return value


class AppConfig(BaseModel):
    model_config = ConfigDict(populate_by_name=True, extra="forbid")

    global_: GlobalConfig = Field(default_factory=GlobalConfig, alias="global")
    connection: ConnectionConfig = Field(default_factory=ConnectionConfig)
    users: UsersConfig = Field(default_factory=UsersConfig)
    ssh: SSHConfig = Field(default_factory=SSHConfig)
    firewall: FirewallConfig = Field(default_factory=FirewallConfig)
    fail2ban: Fail2BanConfig = Field(default_factory=Fail2BanConfig)
    docker: DockerConfig = Field(default_factory=DockerConfig)
    nginx: NginxConfig = Field(default_factory=NginxConfig)
    monitoring: MonitoringConfig = Field(default_factory=MonitoringConfig)
    extras: ExtrasConfig = Field(default_factory=ExtrasConfig)

    @model_validator(mode="after")
    def validate_cross_fields(self) -> "AppConfig":
        if self.ssh.port != 22 and not self.firewall.enable:
            raise ValueError("firewall.enable must be true when ssh.port is not 22")
        if self.users.create_admin_user and not self.users.admin_username:
            raise ValueError("admin_username is required when create_admin_user is true")
        if self.users.create_admin_user and not self.users.admin_pubkey_path:
            raise ValueError("admin_pubkey_path is required when create_admin_user is true")
        if (
            self.ssh.disable_root_login or self.ssh.disable_password_auth
        ) and not self.users.create_admin_user:
            raise ValueError("cannot disable root/password auth without admin user")
        return self


EXAMPLE_CONFIG = """# bootstrapper example config
# Save as config.yaml and edit as needed.

global:
  project_name: "bootstrapper"
  environment: "prod"
  hostname: null
  timezone: "Europe/Istanbul"
  log_path: "/var/log/bootstrapper/bootstrapper.log"
  snapshot_path: "/var/backups/bootstrapper"
  apt_upgrade: true

connection:
  user: "root"
  port: 22
  key_path: "~/.ssh/id_rsa"
  password: null
  sudo_password: null
  timeout_sec: 10
  command_timeout_sec: 30
  retries: 2
  retry_backoff_sec: 1.0

users:
  create_admin_user: true
  admin_username: "deploy"
  admin_pubkey_path: "./keys/deploy.pub"
  passwordless_sudo: true

ssh:
  disable_root_login: true
  disable_password_auth: true
  port: 22
  allow_users: ["deploy"]

firewall:
  enable: true
  allow_tcp: [22, 80, 443]
  allow_udp: []
  custom_rules: []

fail2ban:
  enable: true

docker:
  enable: false

nginx:
  enable: false
  domain: "example.com"
  email: "admin@example.com"

monitoring:
  enable: false
  exporter: "node_exporter"
  allowlist_ips: ["203.0.113.10/32"]

extras:
  swap_gb: 0
  unattended_upgrades: true
"""


def load_config(path: Path, overrides: Optional[Dict[str, Any]] = None) -> AppConfig:
    raw = _load_yaml(path)
    try:
        config = AppConfig.model_validate(raw)
    except ValidationError as exc:
        raise ConfigError(str(exc)) from exc

    if overrides:
        conn = config.connection
        user = overrides.get("user")
        if user:
            conn.user = user
        port = overrides.get("port")
        if port:
            conn.port = port
        key_path = overrides.get("key_path")
        if key_path:
            conn.key_path = key_path
        password = overrides.get("password")
        if password:
            conn.password = password
        timeout = overrides.get("timeout_sec")
        if timeout:
            conn.timeout_sec = timeout

    _expand_paths(config)
    _normalize_allow_users(config)
    _normalize_firewall_ports(config)
    _validate_paths(config)
    return config


def write_example_config(path: Path) -> None:
    path.write_text(EXAMPLE_CONFIG, encoding="utf-8")


def _load_yaml(path: Path) -> Dict[str, Any]:
    if not path.exists():
        raise FileNotFoundError(f"config file not found: {path}")
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not data:
        return {}
    if not isinstance(data, dict):
        raise ValueError("config must be a YAML mapping")
    return data


def _expand_paths(config: AppConfig) -> None:
    config.connection.key_path = os.path.expanduser(config.connection.key_path)
    config.users.admin_pubkey_path = os.path.expanduser(config.users.admin_pubkey_path)
    config.global_.log_path = os.path.expanduser(config.global_.log_path)
    config.global_.snapshot_path = os.path.expanduser(config.global_.snapshot_path)


def _normalize_allow_users(config: AppConfig) -> None:
    if config.users.create_admin_user:
        admin = config.users.admin_username
        if admin and admin not in config.ssh.allow_users:
            config.ssh.allow_users.append(admin)


def _normalize_firewall_ports(config: AppConfig) -> None:
    if config.firewall.enable and config.ssh.port not in config.firewall.allow_tcp:
        config.firewall.allow_tcp.append(config.ssh.port)


def _validate_paths(config: AppConfig) -> None:
    key_path = Path(config.connection.key_path)
    if not key_path.exists() and not config.connection.password:
        raise ConfigError(f"key_path not found: {key_path}")
    if config.users.create_admin_user:
        pubkey = Path(config.users.admin_pubkey_path)
        if not pubkey.exists():
            raise ConfigError(f"admin_pubkey_path not found: {pubkey}")
