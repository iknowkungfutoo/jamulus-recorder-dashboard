from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path

import yaml


@dataclass
class InstanceConfig:
    name: str
    jsonrpc_host: str
    jsonrpc_port: int
    jsonrpc_secret_file: str
    recording_dir: str

    @property
    def jsonrpc_secret(self) -> str:
        return Path(self.jsonrpc_secret_file).read_text(encoding="utf-8").strip()


@dataclass
class AppConfig:
    host: str
    port: int
    session_secret: str
    session_idle_minutes: int
    session_absolute_hours: int


@dataclass
class LockoutConfig:
    soft_lock_minutes: int
    escalation_window_minutes: int


@dataclass
class DiskSpaceConfig:
    warning_threshold_gb: float
    warning_threshold_percent: float
    caution_threshold_percent: float


@dataclass
class SmtpConfig:
    enabled: bool
    host: str
    port: int
    username: str
    password: str
    from_address: str
    to_address: str


@dataclass
class Config:
    app: AppConfig
    lockout: LockoutConfig
    disk_space: DiskSpaceConfig
    smtp: SmtpConfig
    instances: list[InstanceConfig] = field(default_factory=list)

    def instance(self, name: str) -> InstanceConfig:
        for inst in self.instances:
            if inst.name == name:
                return inst
        raise KeyError(f"Unknown instance: {name}")


def load_config(path: str | None = None) -> Config:
    config_path = Path(path or os.environ.get("CONFIG_PATH", "config.yaml"))
    with config_path.open("r", encoding="utf-8") as f:
        raw = yaml.safe_load(f)

    return Config(
        app=AppConfig(**raw["app"]),
        lockout=LockoutConfig(**raw["lockout"]),
        disk_space=DiskSpaceConfig(**raw["disk_space"]),
        smtp=SmtpConfig(**raw["smtp"]),
        instances=[InstanceConfig(**inst) for inst in raw["instances"]],
    )
