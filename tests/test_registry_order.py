from bootstrapper.modules.registry import APPLY_ORDER, ROLLBACK_ORDER


def test_registry_orders_are_deterministic() -> None:
    assert APPLY_ORDER == [
        "core",
        "users",
        "ssh_hardening",
        "firewall",
        "fail2ban",
        "docker",
        "nginx_ssl",
        "monitoring",
    ]
    assert ROLLBACK_ORDER == [
        "firewall",
        "users",
        "fail2ban",
        "docker",
        "nginx_ssl",
        "monitoring",
        "core",
        "ssh_hardening",
    ]
