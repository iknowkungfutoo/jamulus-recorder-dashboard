from __future__ import annotations

import json
import logging
import secrets
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional

import bcrypt

from app.config import LockoutConfig
from app.notify import send_lockout_email

logger = logging.getLogger(__name__)

AUTH_STATE_PATH = Path("app/data/auth_state.json")


@dataclass
class AuthState:
    password_hash: str
    must_change_password: bool = True
    failed_attempts: int = 0
    soft_lock_until: Optional[str] = None
    soft_lock_count: int = 0
    last_soft_lock_cleared_at: Optional[str] = None
    hard_locked: bool = False

    def save(self) -> None:
        AUTH_STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
        AUTH_STATE_PATH.write_text(json.dumps(asdict(self), indent=2), encoding="utf-8")

    @classmethod
    def load(cls) -> "AuthState":
        data = json.loads(AUTH_STATE_PATH.read_text(encoding="utf-8"))
        return cls(**data)


class LoginResult:
    OK = "ok"
    WRONG_PASSWORD = "wrong_password"
    LOCKED_SOFT = "locked_soft"
    LOCKED_HARD = "locked_hard"
    MUST_CHANGE_PASSWORD = "must_change_password"


def ensure_auth_state() -> None:
    if AUTH_STATE_PATH.exists():
        return
    # Initial password is a throwaway random value that is never logged or displayed --
    # the only way in is `python -m app.admin reset-password` over SSH.
    throwaway_password = secrets.token_urlsafe(32)
    password_hash = bcrypt.hashpw(throwaway_password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")
    AuthState(password_hash=password_hash, must_change_password=True).save()
    logger.info(
        "No auth state found; created a new locked initial state. "
        "Run `python -m app.admin reset-password` over SSH to set your password before logging in."
    )


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _parse(ts: Optional[str]) -> Optional[datetime]:
    return datetime.fromisoformat(ts) if ts else None


def attempt_login(password: str, lockout: LockoutConfig, source_ip: str) -> str:
    state = AuthState.load()

    if state.hard_locked:
        logger.warning("Login rejected: hard-locked (source_ip=%s)", source_ip)
        return LoginResult.LOCKED_HARD

    if state.must_change_password:
        logger.warning("Login rejected: password never set (source_ip=%s)", source_ip)
        return LoginResult.MUST_CHANGE_PASSWORD

    now = _now()
    soft_lock_until = _parse(state.soft_lock_until)
    if soft_lock_until and now < soft_lock_until:
        logger.warning("Login rejected: soft-locked until %s (source_ip=%s)", soft_lock_until, source_ip)
        return LoginResult.LOCKED_SOFT

    if soft_lock_until and now >= soft_lock_until:
        state.last_soft_lock_cleared_at = now.isoformat()
        state.soft_lock_until = None
        state.save()

    if bcrypt.checkpw(password.encode("utf-8"), state.password_hash.encode("utf-8")):
        state.failed_attempts = 0
        state.soft_lock_count = 0
        state.save()
        logger.info("Login succeeded (source_ip=%s)", source_ip)
        return LoginResult.OK

    state.failed_attempts += 1
    logger.warning("Login failed: bad password, attempt %d (source_ip=%s)", state.failed_attempts, source_ip)

    if state.failed_attempts < 5:
        state.save()
        return LoginResult.WRONG_PASSWORD

    state.failed_attempts = 0
    last_cleared = _parse(state.last_soft_lock_cleared_at)
    escalate = (
        last_cleared is not None
        and now - last_cleared <= timedelta(minutes=lockout.escalation_window_minutes)
    )

    if escalate:
        state.hard_locked = True
        state.save()
        logger.error("Account hard-locked after repeated soft locks (source_ip=%s)", source_ip)
        send_lockout_email("hard", source_ip)
        return LoginResult.LOCKED_HARD

    state.soft_lock_until = (now + timedelta(minutes=lockout.soft_lock_minutes)).isoformat()
    state.soft_lock_count += 1
    state.save()
    logger.error("Account soft-locked for %d minutes (source_ip=%s)", lockout.soft_lock_minutes, source_ip)
    send_lockout_email("soft", source_ip, minutes=lockout.soft_lock_minutes)
    return LoginResult.LOCKED_SOFT
