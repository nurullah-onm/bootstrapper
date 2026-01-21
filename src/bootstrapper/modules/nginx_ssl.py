import shlex
from typing import Dict, List

from bootstrapper.context import Context
from bootstrapper.exceptions import SnapshotError
from bootstrapper.modules.base import Module


class NginxSSLModule(Module):
    name = "nginx_ssl"

    def enabled(self, ctx: Context) -> bool:
        return ctx.config.nginx.enable

    def check(self, ctx: Context) -> Dict:
        installed = _command_exists(ctx, "nginx")
        domain = ctx.config.nginx.domain
        site_enabled = False
        if domain:
            site_enabled = ctx.ssh.exists(f"/etc/nginx/sites-enabled/{domain}")
        return {"installed": installed, "site_enabled": site_enabled}

    def plan(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        if not check_data["installed"]:
            actions.append("install nginx")
        if ctx.config.nginx.domain and not check_data["site_enabled"]:
            actions.append("configure nginx site")
        if ctx.config.nginx.domain and ctx.config.nginx.email:
            actions.append("request certbot cert")
        return actions

    def apply(self, ctx: Context, check_data: Dict) -> List[str]:
        actions: List[str] = []
        domain = ctx.config.nginx.domain
        email = ctx.config.nginx.email

        if not check_data["installed"]:
            ctx.ssh.run("apt-get update", sudo=True)
            ctx.ssh.run("apt-get install -y nginx", sudo=True)
            actions.append("installed nginx")

        if domain:
            site_path = f"/etc/nginx/sites-available/{domain}"
            enabled_path = f"/etc/nginx/sites-enabled/{domain}"
            root_dir = f"/var/www/{domain}/html"
            ctx.snapshot.backup_file(site_path)
            ctx.ssh.run(f"mkdir -p {shlex.quote(root_dir)}", sudo=True)
            ctx.ssh.write(f"{root_dir}/index.html", _default_index(domain), mode="0644")
            ctx.ssh.write(site_path, _site_config(domain, root_dir), mode="0644")
            if not ctx.ssh.exists(enabled_path):
                link_cmd = f"ln -s {shlex.quote(site_path)} {shlex.quote(enabled_path)}"
                ctx.ssh.run(link_cmd, sudo=True)
            ctx.ssh.run("nginx -t", sudo=True)
            ctx.ssh.run("systemctl restart nginx", sudo=True)
            actions.append("configured nginx site")

            if ctx.config.firewall.enable:
                ctx.ssh.run("ufw allow 80/tcp", sudo=True, check=False)
                ctx.ssh.run("ufw allow 443/tcp", sudo=True, check=False)

            if email:
                ctx.ssh.run("apt-get install -y certbot python3-certbot-nginx", sudo=True)
                certbot_cmd = (
                    f"certbot --nginx -d {shlex.quote(domain)} "
                    "--non-interactive --agree-tos "
                    f"-m {shlex.quote(email)} --redirect"
                )
                ctx.ssh.run(certbot_cmd, sudo=True, check=False)
                actions.append("requested certbot certificate")

        return actions

    def rollback(self, ctx: Context, snapshot_id: str) -> List[str]:
        actions: List[str] = []
        restored = False
        if ctx.snapshot.restore_dir("/etc/nginx/sites-available"):
            restored = True
            actions.append("restored sites-available")
        if ctx.snapshot.restore_dir("/etc/nginx/sites-enabled"):
            restored = True
            actions.append("restored sites-enabled")
        if restored:
            ctx.ssh.run("nginx -t", sudo=True, check=False)
            ctx.ssh.run("systemctl restart nginx", sudo=True, check=False)
            actions.append("restarted nginx")
        return actions

    def rollback_safe(self, ctx: Context, snapshot_id: str) -> bool:
        required = ["etc/nginx/sites-available", "etc/nginx/sites-enabled"]
        try:
            return not ctx.snapshot.validate_snapshot(required)
        except SnapshotError:
            return False


def _command_exists(ctx: Context, cmd: str) -> bool:
    result = ctx.ssh.run(f"command -v {shlex.quote(cmd)}", sudo=True, check=False)
    return result.exit_code == 0


def _default_index(domain: str) -> str:
    return f"<html><head><title>{domain}</title></head><body><h1>{domain}</h1></body></html>\n"


def _site_config(domain: str, root_dir: str) -> str:
    return (
        "server {\n"
        "    listen 80;\n"
        f"    server_name {domain};\n"
        f"    root {root_dir};\n"
        "    index index.html;\n"
        "    location / {\n"
        "        try_files $uri $uri/ =404;\n"
        "    }\n"
        "}\n"
    )
