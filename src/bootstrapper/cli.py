import json
import os
import time
from pathlib import Path
from typing import Callable, Optional, TypeVar

import typer
from rich.console import Console
from rich.progress import BarColumn, Progress, SpinnerColumn, TextColumn
from rich.table import Table

from bootstrapper import __version__
from bootstrapper.config import AppConfig, load_config, write_example_config
from bootstrapper.context import Context
from bootstrapper.doctor import DoctorCheck, run_doctor
from bootstrapper.exceptions import BootstrapperError, ConfigError, SSHConnectError
from bootstrapper.logger import setup_logger
from bootstrapper.modules.registry import APPLY_ORDER, ROLLBACK_ORDER, ordered_specs, registry
from bootstrapper.report import Report, write_remote_report
from bootstrapper.snapshot import SnapshotManager, make_snapshot_id
from bootstrapper.ssh_client import SSHClient

app = typer.Typer(add_completion=False)
console = Console()
T = TypeVar("T")


@app.command()
def init(output: str = "config.yaml", force: bool = False) -> None:
    """Generate an example config.yaml in the current directory."""
    if not force and Path(output).exists():
        raise typer.BadParameter(f"{output} already exists. Use --force to overwrite.")
    write_example_config(Path(output))
    console.print(f"Wrote example config to {output}")


@app.command()
def plan(
    config: str = typer.Option(..., "--config"),
    host: str = typer.Option(..., "--host"),
    user: Optional[str] = typer.Option(None, "--user"),
    port: Optional[int] = typer.Option(None, "--port"),
    key: Optional[str] = typer.Option(None, "--key"),
    password: Optional[str] = typer.Option(None, "--password"),
    sudo_password: Optional[str] = typer.Option(None, "--sudo-password"),
    timeout_sec: Optional[int] = typer.Option(None, "--timeout"),
    command_timeout_sec: Optional[int] = typer.Option(None, "--command-timeout"),
    retries: Optional[int] = typer.Option(None, "--retries"),
    retry_backoff_sec: Optional[float] = typer.Option(None, "--retry-backoff"),
    verbose: bool = typer.Option(False, "--verbose"),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    def _run() -> None:
        cfg = _load_config(
            Path(config),
            user,
            port,
            key,
            password,
            sudo_password,
            timeout_sec,
            command_timeout_sec,
            retries,
            retry_backoff_sec,
        )
        logger = setup_logger("bootstrapper", cfg.global_.log_path, verbose)

        with _connect(cfg, host) as ssh:
            ctx = Context(config=cfg, host=host, ssh=ssh, logger=logger)
            results = {}
            for spec in ordered_specs(APPLY_ORDER):
                module = spec.module
                if not module.enabled(ctx):
                    continue
                check_data = module.check(ctx)
                actions = module.plan(ctx, check_data)
                results[spec.name] = {"plan": actions, "check": check_data}

        if json_output:
            console.print(json.dumps(results, indent=2))
            return

        _print_context_header("Plan", host, cfg, Path(config))
        table = Table(title="Planned Changes")
        table.add_column("Module")
        table.add_column("Actions")
        for name, data in results.items():
            actions = data["plan"]
            table.add_row(name, _format_actions(actions))
        console.print(table)

    _run_with_errors(_run)


@app.command()
def apply(
    config: str = typer.Option(..., "--config"),
    host: str = typer.Option(..., "--host"),
    user: Optional[str] = typer.Option(None, "--user"),
    port: Optional[int] = typer.Option(None, "--port"),
    key: Optional[str] = typer.Option(None, "--key"),
    password: Optional[str] = typer.Option(None, "--password"),
    sudo_password: Optional[str] = typer.Option(None, "--sudo-password"),
    timeout_sec: Optional[int] = typer.Option(None, "--timeout"),
    command_timeout_sec: Optional[int] = typer.Option(None, "--command-timeout"),
    retries: Optional[int] = typer.Option(None, "--retries"),
    retry_backoff_sec: Optional[float] = typer.Option(None, "--retry-backoff"),
    verbose: bool = typer.Option(False, "--verbose"),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    def _run() -> None:
        cfg = _load_config(
            Path(config),
            user,
            port,
            key,
            password,
            sudo_password,
            timeout_sec,
            command_timeout_sec,
            retries,
            retry_backoff_sec,
        )
        logger = setup_logger("bootstrapper", cfg.global_.log_path, verbose)

        snapshot_id = make_snapshot_id()
        started = time.time()
        report = Report(kind="apply", snapshot_id=snapshot_id, host=host, started_at=started)

        with _connect(cfg, host) as ssh:
            ctx = Context(config=cfg, host=host, ssh=ssh, logger=logger, snapshot_id=snapshot_id)
            ctx.snapshot = SnapshotManager(
                ssh=ssh,
                base_path=cfg.global_.snapshot_path,
                snapshot_id=snapshot_id,
            )
            ctx.report = report

            ctx.snapshot.create_snapshot(admin_username=cfg.users.admin_username)

            modules = [
                spec.module
                for spec in ordered_specs(APPLY_ORDER)
                if spec.module.enabled(ctx)
            ]
            if not json_output:
                _print_context_header("Apply", host, cfg, Path(config), snapshot_id)
            progress = Progress(
                SpinnerColumn(),
                TextColumn("{task.description}"),
                BarColumn(),
                TextColumn("{task.completed}/{task.total}"),
            )
            with progress:
                task = progress.add_task("Applying", total=len(modules))
                for module in modules:
                    progress.update(task, description=f"{module.name}")
                    try:
                        check_data = module.check(ctx)
                        actions = module.apply(ctx, check_data)
                        report.add_module_actions(module.name, actions)
                    except Exception as exc:
                        message = f"{module.name} failed: {exc}"
                        logger.error(message)
                        report.add_error(message)
                        break
                    finally:
                        progress.advance(task)

            report.finalize()
            report_path = write_remote_report(ssh, report, _report_dir(cfg), prefix="report")

        if json_output:
            console.print(report.to_json())
            return

        console.print("Apply completed.")
        console.print(f"Snapshot ID: {snapshot_id}")
        console.print(f"Report: {report_path}")
        _print_action_summary(report)

    _run_with_errors(_run)


@app.command()
def status(
    config: str = typer.Option(..., "--config"),
    host: str = typer.Option(..., "--host"),
    user: Optional[str] = typer.Option(None, "--user"),
    port: Optional[int] = typer.Option(None, "--port"),
    key: Optional[str] = typer.Option(None, "--key"),
    password: Optional[str] = typer.Option(None, "--password"),
    sudo_password: Optional[str] = typer.Option(None, "--sudo-password"),
    timeout_sec: Optional[int] = typer.Option(None, "--timeout"),
    command_timeout_sec: Optional[int] = typer.Option(None, "--command-timeout"),
    retries: Optional[int] = typer.Option(None, "--retries"),
    retry_backoff_sec: Optional[float] = typer.Option(None, "--retry-backoff"),
    verbose: bool = typer.Option(False, "--verbose"),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    def _run() -> None:
        cfg = _load_config(
            Path(config),
            user,
            port,
            key,
            password,
            sudo_password,
            timeout_sec,
            command_timeout_sec,
            retries,
            retry_backoff_sec,
        )
        logger = setup_logger("bootstrapper", cfg.global_.log_path, verbose)

        with _connect(cfg, host) as ssh:
            ctx = Context(config=cfg, host=host, ssh=ssh, logger=logger)
            results = {}
            for spec in ordered_specs(APPLY_ORDER):
                module = spec.module
                if not module.enabled(ctx):
                    continue
                check_data = module.check(ctx)
                plan_actions = module.plan(ctx, check_data)
                drift = module.drift(ctx, check_data)
                if drift:
                    status_value = "DRIFT"
                elif plan_actions:
                    status_value = "MISSING"
                else:
                    status_value = "OK"
                results[spec.name] = {
                    "status": status_value,
                    "plan": plan_actions,
                    "drift": drift,
                }

        if json_output:
            console.print(json.dumps(results, indent=2))
            return

        _print_context_header("Status", host, cfg, Path(config))
        table = Table(title="Module Status")
        table.add_column("Module")
        table.add_column("Status")
        table.add_column("Details")
        summary = {"OK": 0, "MISSING": 0, "DRIFT": 0}
        for name, data in results.items():
            details = _format_actions(data["plan"]) if data["plan"] else "no changes"
            status_value = data["status"]
            summary[status_value] = summary.get(status_value, 0) + 1
            table.add_row(name, _style_status(status_value), details)
        console.print(table)
        console.print(
            f"OK: {summary['OK']}  MISSING: {summary['MISSING']}  DRIFT: {summary['DRIFT']}"
        )

    _run_with_errors(_run)


@app.command()
def rollback(
    config: str = typer.Option("config.yaml", "--config"),
    host: str = typer.Option(..., "--host"),
    to: str = typer.Option(..., "--to"),
    force: bool = typer.Option(False, "--force"),
    user: Optional[str] = typer.Option(None, "--user"),
    port: Optional[int] = typer.Option(None, "--port"),
    key: Optional[str] = typer.Option(None, "--key"),
    password: Optional[str] = typer.Option(None, "--password"),
    sudo_password: Optional[str] = typer.Option(None, "--sudo-password"),
    timeout_sec: Optional[int] = typer.Option(None, "--timeout"),
    command_timeout_sec: Optional[int] = typer.Option(None, "--command-timeout"),
    retries: Optional[int] = typer.Option(None, "--retries"),
    retry_backoff_sec: Optional[float] = typer.Option(None, "--retry-backoff"),
    verbose: bool = typer.Option(False, "--verbose"),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    def _run() -> None:
        if not force:
            raise typer.BadParameter("--force is required to run rollback safely.")

        cfg = _load_config(
            Path(config),
            user,
            port,
            key,
            password,
            sudo_password,
            timeout_sec,
            command_timeout_sec,
            retries,
            retry_backoff_sec,
        )
        logger = setup_logger("bootstrapper", cfg.global_.log_path, verbose)

        started = time.time()
        report = Report(kind="rollback", snapshot_id=to, host=host, started_at=started)

        with _connect(cfg, host) as ssh:
            snapshot_dir = os.path.join(cfg.global_.snapshot_path, to)
            if not ssh.exists(snapshot_dir):
                raise typer.BadParameter(f"snapshot not found: {to}")

            ctx = Context(config=cfg, host=host, ssh=ssh, logger=logger, snapshot_id=to)
            ctx.snapshot = SnapshotManager(
                ssh=ssh,
                base_path=cfg.global_.snapshot_path,
                snapshot_id=to,
                create=False,
            )

            missing = ctx.snapshot.validate_snapshot(verify_hashes=True)
            if missing:
                raise typer.BadParameter(f"snapshot incomplete: missing {', '.join(missing)}")

            if not json_output:
                _print_context_header("Rollback", host, cfg, Path(config), to)

            plan_lines = ctx.snapshot.describe_restore_plan()
            if json_output:
                console.print(json.dumps({"rollback_plan": plan_lines}, indent=2))
            else:
                plan_table = Table(title=f"Rollback Plan {to}")
                plan_table.add_column("Item")
                for line in plan_lines:
                    plan_table.add_row(line)
                console.print(plan_table)

            actions = {}
            spec_by_name = {spec.name: spec for spec in ordered_specs(APPLY_ORDER)}
            for name in ROLLBACK_ORDER:
                spec = spec_by_name.get(name)
                if not spec:
                    continue
                module = spec.module
                if not module.enabled(ctx):
                    continue
                if not module.rollback_safe(ctx, to):
                    raise typer.BadParameter(f"rollback unsafe for module {name}")
                try:
                    result = module.rollback(ctx, to)
                    actions[name] = result
                    report.add_module_actions(name, result)
                except Exception as exc:
                    logger.error(f"rollback {name} failed: {exc}")
                    report.add_error(f"{name}: {exc}")

            report.finalize()
            report_path = write_remote_report(ssh, report, _report_dir(cfg), prefix="rollback")

        if json_output:
            console.print(report.to_json())
            return

        console.print(f"Rollback for snapshot {to} completed.")
        console.print(f"Report: {report_path}")
        _print_action_summary(report)

    _run_with_errors(_run)


@app.command()
def modules() -> None:
    specs = registry()
    table = Table(title="Bootstrapper Modules")
    table.add_column("Name")
    table.add_column("Stage")
    table.add_column("Dependencies")
    for name in APPLY_ORDER:
        spec = specs.get(name)
        if not spec:
            continue
        deps = ", ".join(spec.dependencies) if spec.dependencies else "-"
        table.add_row(spec.name, spec.stage, deps)
    console.print(table)


@app.command()
def doctor(
    config: str = typer.Option(..., "--config"),
    host: str = typer.Option(..., "--host"),
    user: Optional[str] = typer.Option(None, "--user"),
    port: Optional[int] = typer.Option(None, "--port"),
    key: Optional[str] = typer.Option(None, "--key"),
    password: Optional[str] = typer.Option(None, "--password"),
    sudo_password: Optional[str] = typer.Option(None, "--sudo-password"),
    timeout_sec: Optional[int] = typer.Option(None, "--timeout"),
    command_timeout_sec: Optional[int] = typer.Option(None, "--command-timeout"),
    retries: Optional[int] = typer.Option(None, "--retries"),
    retry_backoff_sec: Optional[float] = typer.Option(None, "--retry-backoff"),
    verbose: bool = typer.Option(False, "--verbose"),
    json_output: bool = typer.Option(False, "--json"),
) -> None:
    def _run() -> None:
        cfg = _load_config(
            Path(config),
            user,
            port,
            key,
            password,
            sudo_password,
            timeout_sec,
            command_timeout_sec,
            retries,
            retry_backoff_sec,
        )
        logger = setup_logger("bootstrapper", cfg.global_.log_path, verbose)

        with _connect(cfg, host) as ssh:
            ctx = Context(config=cfg, host=host, ssh=ssh, logger=logger)
            checks = run_doctor(ctx)

        if json_output:
            console.print(json.dumps(_doctor_to_json(checks), indent=2))
            return

        _print_context_header("Doctor", host, cfg, Path(config))
        _print_doctor_table(checks)

    _run_with_errors(_run)


@app.command()
def version() -> None:
    console.print(__version__)


def _load_config(
    path: Path,
    user: Optional[str],
    port: Optional[int],
    key_path: Optional[str],
    password: Optional[str],
    sudo_password: Optional[str],
    timeout_sec: Optional[int],
    command_timeout_sec: Optional[int],
    retries: Optional[int],
    retry_backoff_sec: Optional[float],
) -> AppConfig:
    overrides = {
        "user": user,
        "port": port,
        "key_path": key_path,
        "password": password,
        "sudo_password": sudo_password,
        "timeout_sec": timeout_sec,
        "command_timeout_sec": command_timeout_sec,
        "retries": retries,
        "retry_backoff_sec": retry_backoff_sec,
    }
    try:
        return load_config(path, overrides)
    except ConfigError as exc:
        raise typer.BadParameter(str(exc)) from exc


def _connect(cfg: AppConfig, host: str) -> SSHClient:
    return SSHClient(
        host=host,
        user=cfg.connection.user,
        port=cfg.connection.port,
        key_path=cfg.connection.key_path,
        password=cfg.connection.password,
        sudo_password=cfg.connection.sudo_password,
        timeout=cfg.connection.timeout_sec,
        command_timeout=cfg.connection.command_timeout_sec,
        retries=cfg.connection.retries,
        retry_backoff_sec=cfg.connection.retry_backoff_sec,
    )


def _report_dir(cfg: AppConfig) -> str:
    return os.path.dirname(cfg.global_.log_path) or "/var/log/bootstrapper"


def _run_with_errors(func: Callable[[], T]) -> T:
    try:
        return func()
    except SSHConnectError as exc:
        console.print(f"SSH error: {exc}")
        raise typer.Exit(code=1) from exc
    except BootstrapperError as exc:
        console.print(f"Error: {exc}")
        raise typer.Exit(code=1) from exc


def _format_actions(actions: list[str]) -> str:
    if not actions:
        return "no changes"
    return "\n".join(f"- {action}" for action in actions)


def _style_status(status: str) -> str:
    palette = {
        "OK": "green",
        "MISSING": "yellow",
        "DRIFT": "red",
        "WARN": "yellow",
        "FAIL": "red",
    }
    color = palette.get(status, "white")
    return f"[{color}]{status}[/]"


def _print_context_header(
    title: str,
    host: str,
    cfg: AppConfig,
    config_path: Path,
    snapshot: str | None = None,
) -> None:
    table = Table(title=title, show_header=False)
    table.add_row("Host", host)
    table.add_row("User", cfg.connection.user)
    table.add_row("Port", str(cfg.connection.port))
    table.add_row("Config", str(config_path))
    if snapshot:
        table.add_row("Snapshot", snapshot)
    console.print(table)


def _print_action_summary(report: Report) -> None:
    table = Table(title="Summary")
    table.add_column("Module")
    table.add_column("Actions")
    for name, data in report.modules.items():
        actions = data.get("actions", [])
        table.add_row(name, _format_actions(actions))
    console.print(table)

    if report.errors:
        console.print("Errors detected:")
        for error in report.errors:
            console.print(f"- {error}")


def _print_doctor_table(checks: list[DoctorCheck]) -> None:
    table = Table(title="Doctor")
    table.add_column("Check")
    table.add_column("Status")
    table.add_column("Detail")
    for check in checks:
        table.add_row(check.name, _style_status(check.status), check.detail)
    console.print(table)


def _doctor_to_json(checks: list[DoctorCheck]) -> dict[str, dict[str, str]]:
    return {check.name: {"status": check.status, "detail": check.detail} for check in checks}
