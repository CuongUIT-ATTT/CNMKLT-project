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


def require_bmv2() -> str:
    executable = shutil.which("simple_switch_grpc")
    if executable is None:
        raise RuntimeError("BLOCKED: simple_switch_grpc is not installed")
    return executable


def build_switch_command(
    config: LabConfig,
    pipeline_json: Path,
    interfaces: Iterable[tuple[int, str]],
) -> list[str]:
    executable = require_bmv2()
    command = [
        executable,
        "--device-id",
        str(config.device_id),
        "--grpc-server-addr",
        config.grpc_address,
        "--thrift-port",
        str(config.thrift_port),
    ]
    for port, interface in interfaces:
        command.extend(["-i", f"{port}@{interface}"])
    command.append(str(pipeline_json))
    return command


def launch_switch(
    config: LabConfig,
    pipeline_json: Path,
    interfaces: Iterable[tuple[int, str]],
    log_path: Path,
) -> SwitchProcess:
    command = build_switch_command(config, pipeline_json, interfaces)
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
