"""Launch and terminate BMv2 only when the target lab tools are installed."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import json
import os
import shutil
import signal
import subprocess
from typing import Iterable

from topology.config import LabConfig


@dataclass
class SwitchProcess:
    process: subprocess.Popen[str]
    command: tuple[str, ...]
    log_path: Path


def require_bmv2(executable: str | Path | None = None) -> str:
    """Return a usable BMv2 gRPC switch binary.

    The implicit PATH lookup is kept for existing runners. TC01b can pass an
    explicit absolute path so optimized and stock BMv2 installations cannot be
    confused by the caller's PATH order.
    """
    if executable is not None:
        candidate = Path(executable).expanduser()
        if not candidate.is_absolute():
            raise RuntimeError(
                "BLOCKED: explicit simple_switch_grpc path must be absolute"
            )
        candidate = candidate.resolve()
        if (
            candidate.name != "simple_switch_grpc"
            or not candidate.is_file()
            or not os.access(candidate, os.X_OK)
        ):
            raise RuntimeError(
                f"BLOCKED: explicit BMv2 executable is unavailable or not executable: {candidate}"
            )
        return str(candidate)

    resolved = shutil.which("simple_switch_grpc")
    if resolved is None:
        raise RuntimeError("BLOCKED: simple_switch_grpc is not installed")
    return resolved


def validate_switch_command(
    command: Iterable[str],
    config: LabConfig,
    pipeline_json: Path,
    interfaces: Iterable[tuple[int, str]],
) -> None:
    """Require the pinned BMv2 general/target argument boundary exactly."""
    pipeline = str(pipeline_json.resolve())
    expected = [
        "--device-id",
        str(config.device_id),
        "--thrift-port",
        str(config.thrift_port),
    ]
    for port, interface in interfaces:
        expected.extend(["-i", f"{port}@{interface}"])
    expected.extend([pipeline, "--", "--grpc-server-addr", config.grpc_address])
    actual = list(command)
    if (
        not actual
        or not Path(actual[0]).is_absolute()
        or Path(actual[0]).name != "simple_switch_grpc"
        or actual[1:] != expected
    ):
        raise ValueError(
            "invalid BMv2 argv: expected an absolute simple_switch_grpc executable, "
            "configured general options and interfaces, the absolute pipeline JSON, "
            "one '--' separator, then the configured gRPC address"
        )


def build_switch_command(
    config: LabConfig,
    pipeline_json: Path,
    interfaces: Iterable[tuple[int, str]],
    executable: str | Path | None = None,
) -> list[str]:
    executable = require_bmv2(executable)
    interface_pairs = list(interfaces)
    command = [
        executable,
        "--device-id",
        str(config.device_id),
        "--thrift-port",
        str(config.thrift_port),
    ]
    for port, interface in interface_pairs:
        command.extend(["-i", f"{port}@{interface}"])
    # The positional JSON stays with BMv2 options; the gRPC frontend parses
    # its target-specific options only after the separator.
    command.extend([str(pipeline_json.resolve()), "--", "--grpc-server-addr", config.grpc_address])
    validate_switch_command(command, config, pipeline_json, interface_pairs)
    return command


def launch_switch(
    config: LabConfig,
    pipeline_json: Path,
    interfaces: Iterable[tuple[int, str]],
    log_path: Path,
    executable: str | Path | None = None,
) -> SwitchProcess:
    command = build_switch_command(
        config,
        pipeline_json,
        interfaces,
        executable=executable,
    )
    log_path.parent.mkdir(parents=True, exist_ok=True)
    log_handle = log_path.open("w", encoding="utf-8")
    process = subprocess.Popen(command, stdout=log_handle, stderr=subprocess.STDOUT, text=True)
    log_handle.close()
    metadata_path = log_path.with_suffix(".json")
    metadata_path.write_text(
        json.dumps({"pid": process.pid, "command": command}, indent=2) + "\n",
        encoding="utf-8",
    )
    return SwitchProcess(process=process, command=tuple(command), log_path=log_path)


def stop_switch(switch: SwitchProcess | None, timeout: float = 5.0) -> None:
    if switch is None or switch.process.poll() is not None:
        return
    switch.process.send_signal(signal.SIGTERM)
    try:
        switch.process.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        switch.process.kill()
        switch.process.wait(timeout=timeout)
