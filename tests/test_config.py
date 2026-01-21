from pathlib import Path

from bootstrapper.config import load_config


def test_load_config_and_overrides(tmp_path: Path) -> None:
    key_path = tmp_path / "id_rsa"
    key_path.write_text("dummy", encoding="utf-8")
    pubkey_path = tmp_path / "deploy.pub"
    pubkey_path.write_text("ssh-ed25519 AAAA test@example", encoding="utf-8")

    config_text = f"""
    global:
      project_name: "demo"
      environment: "stage"
      timezone: "UTC"
      log_path: "./logs/bootstrapper.log"
      snapshot_path: "/var/backups/bootstrapper"
      apt_upgrade: false
    connection:
      user: "root"
      port: 22
      key_path: "{key_path}"
      timeout_sec: 5
    users:
      create_admin_user: true
      admin_username: "deploy"
      admin_pubkey_path: "{pubkey_path}"
      passwordless_sudo: true
    ssh:
      disable_root_login: true
      disable_password_auth: true
      port: 2222
      allow_users: []
    firewall:
      enable: true
      allow_tcp: [22]
      allow_udp: []
      custom_rules: []
    fail2ban:
      enable: true
    docker:
      enable: false
    nginx:
      enable: false
      domain: null
      email: null
    monitoring:
      enable: false
      allowlist_ips: []
    extras:
      swap_gb: 0
      unattended_upgrades: true
    """
    path = tmp_path / "config.yaml"
    path.write_text(config_text, encoding="utf-8")

    cfg = load_config(path, {"user": "admin", "port": 2200})
    assert cfg.connection.user == "admin"
    assert cfg.connection.port == 2200
    assert "deploy" in cfg.ssh.allow_users
