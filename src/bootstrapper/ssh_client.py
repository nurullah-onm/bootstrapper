import shlex
import socket
import time
import uuid
from dataclasses import dataclass
from typing import Optional

import paramiko

from bootstrapper.exceptions import SSHCommandError, SSHConnectError, SSHFileError


@dataclass
class Completed:
    exit_code: int
    stdout: str
    stderr: str


class SSHClient:
    def __init__(
        self,
        host: str,
        user: str,
        port: int = 22,
        key_path: Optional[str] = None,
        password: Optional[str] = None,
        timeout: int = 10,
        command_timeout: int = 30,
        retries: int = 2,
        retry_backoff_sec: float = 1.0,
        sudo_password: Optional[str] = None,
    ) -> None:
        self.host = host
        self.user = user
        self.port = port
        self.key_path = key_path
        self.password = password
        self.timeout = timeout
        self.command_timeout = command_timeout
        self.retries = max(0, retries)
        self.retry_backoff_sec = max(0.1, retry_backoff_sec)
        self.sudo_password = sudo_password

        self._client = paramiko.SSHClient()
        self._client.load_system_host_keys()
        self._client.set_missing_host_key_policy(paramiko.AutoAddPolicy())

        try:
            self._client.connect(
                hostname=host,
                username=user,
                port=port,
                key_filename=key_path,
                password=password,
                timeout=timeout,
                banner_timeout=timeout,
                auth_timeout=timeout,
                allow_agent=True,
                look_for_keys=True,
            )
        except (paramiko.AuthenticationException, paramiko.SSHException, OSError) as exc:
            raise SSHConnectError(host=host, message=str(exc), original=exc) from exc

        transport = self._client.get_transport()
        if transport:
            transport.set_keepalive(10)

        try:
            self._sftp = self._client.open_sftp()
        except (paramiko.SSHException, OSError) as exc:
            raise SSHConnectError(host=host, message=str(exc), original=exc) from exc

    def close(self) -> None:
        try:
            self._sftp.close()
        finally:
            self._client.close()

    def run(
        self,
        cmd: str,
        sudo: bool = False,
        check: bool = True,
        timeout: Optional[int] = None,
    ) -> Completed:
        attempt = 0
        last_error: Optional[Exception] = None
        while attempt <= self.retries:
            try:
                return self._run_once(cmd, sudo=sudo, check=check, timeout=timeout)
            except (paramiko.SSHException, socket.timeout, EOFError, OSError) as exc:
                last_error = exc
                if attempt >= self.retries:
                    break
                backoff = self.retry_backoff_sec * (2**attempt)
                time.sleep(backoff)
                attempt += 1
            except SSHCommandError as exc:
                if check:
                    raise exc
                return Completed(exc.exit_code or 1, exc.stdout, exc.stderr)

        message = str(last_error) if last_error else "unknown error"
        raise SSHCommandError(command=cmd, message=message)

    def _run_once(
        self,
        cmd: str,
        sudo: bool = False,
        check: bool = True,
        timeout: Optional[int] = None,
    ) -> Completed:
        full_cmd = cmd
        if sudo:
            if self.sudo_password:
                full_cmd = f"sudo -S -p '' {cmd}"
            else:
                full_cmd = f"sudo -n {cmd}"
        command_timeout = timeout or self.command_timeout
        try:
            stdin, stdout, stderr = self._client.exec_command(full_cmd, timeout=command_timeout)
            if sudo and self.sudo_password:
                stdin.write(f"{self.sudo_password}\n")
                stdin.flush()
            channel = stdout.channel
            channel.settimeout(command_timeout)
            exit_code = channel.recv_exit_status()
            out = stdout.read().decode("utf-8", errors="ignore")
            err = stderr.read().decode("utf-8", errors="ignore")
        except Exception as exc:
            raise SSHCommandError(command=full_cmd, message=str(exc)) from exc

        if check and exit_code != 0:
            raise SSHCommandError(
                command=full_cmd,
                exit_code=exit_code,
                stdout=out,
                stderr=err,
                message="command failed",
            )
        return Completed(exit_code, out, err)

    def put(self, local_path: str, remote_path: str) -> None:
        try:
            self._sftp.put(local_path, remote_path)
        except OSError as exc:
            raise SSHFileError(path=remote_path, message=str(exc)) from exc

    def get(self, remote_path: str, local_path: str) -> None:
        try:
            self._sftp.get(remote_path, local_path)
        except OSError as exc:
            raise SSHFileError(path=remote_path, message=str(exc)) from exc

    def exists(self, path: str) -> bool:
        cmd = f"test -e {shlex.quote(path)}"
        result = self.run(cmd, sudo=True, check=False)
        return result.exit_code == 0

    def read(self, path: str) -> str:
        result = self.run(f"cat {shlex.quote(path)}", sudo=True, check=False)
        if result.exit_code != 0:
            return ""
        return result.stdout

    def write(
        self,
        path: str,
        content: str,
        mode: Optional[str] = None,
        owner: Optional[str] = None,
    ) -> None:
        temp_path = f"/tmp/bootstrapper-{uuid.uuid4().hex}"
        try:
            with self._sftp.open(temp_path, "w") as handle:
                handle.write(content)
        except OSError as exc:
            raise SSHFileError(path=temp_path, message=str(exc)) from exc

        self.run(f"mv {shlex.quote(temp_path)} {shlex.quote(path)}", sudo=True)
        if mode:
            self.run(f"chmod {shlex.quote(mode)} {shlex.quote(path)}", sudo=True)
        if owner:
            self.run(f"chown {shlex.quote(owner)} {shlex.quote(path)}", sudo=True)

    def mkdir(self, path: str) -> None:
        self.run(f"mkdir -p {shlex.quote(path)}", sudo=True)

    def read_os_release(self) -> str:
        return self.read("/etc/os-release")

    def __enter__(self) -> "SSHClient":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()
