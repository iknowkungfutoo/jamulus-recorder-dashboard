from __future__ import annotations

import io
import logging
import shutil
import wave
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, Optional

logger = logging.getLogger(__name__)

AUDIO_EXTENSIONS = {".wav"}
PROJECT_EXTENSIONS = {".rpp", ".lof"}


class PathTraversalError(Exception):
    pass


@dataclass
class RecordingFile:
    name: str
    size_bytes: int
    kind: str  # "audio" or "project"


@dataclass
class Session:
    name: str
    modified_at: float
    total_size_bytes: int
    track_count: int
    duration_seconds: Optional[float]
    files: list[RecordingFile]


def resolve_within(base_dir: Path, relative: str) -> Path:
    base = base_dir.resolve()
    target = (base / relative).resolve()
    if base != target and base not in target.parents:
        logger.warning("Path traversal attempt rejected: base=%s relative=%s", base, relative)
        raise PathTraversalError(f"Path escapes recording directory: {relative}")
    return target


def _file_kind(path: Path) -> Optional[str]:
    suffix = path.suffix.lower()
    if suffix in AUDIO_EXTENSIONS:
        return "audio"
    if suffix in PROJECT_EXTENSIONS:
        return "project"
    return None


def _estimate_duration(session_dir: Path) -> Optional[float]:
    for path in session_dir.iterdir():
        if path.suffix.lower() != ".wav":
            continue
        try:
            with wave.open(str(path), "rb") as wav_file:
                frames = wav_file.getnframes()
                rate = wav_file.getframerate()
                if rate:
                    return frames / rate
        except (wave.Error, EOFError, OSError):
            logger.debug("Could not read WAV header for duration estimate: %s", path, exc_info=True)
    return None


def list_sessions(recording_dir: str) -> list[Session]:
    base = Path(recording_dir)
    if not base.is_dir():
        logger.warning("Recording directory does not exist: %s", recording_dir)
        return []

    sessions = []
    for entry in sorted(base.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not entry.is_dir():
            continue
        files = []
        total_size = 0
        track_count = 0
        for f in entry.iterdir():
            if not f.is_file():
                continue
            kind = _file_kind(f)
            if kind is None:
                continue
            size = f.stat().st_size
            total_size += size
            if kind == "audio":
                track_count += 1
            files.append(RecordingFile(name=f.name, size_bytes=size, kind=kind))
        sessions.append(
            Session(
                name=entry.name,
                modified_at=entry.stat().st_mtime,
                total_size_bytes=total_size,
                track_count=track_count,
                duration_seconds=_estimate_duration(entry),
                files=sorted(files, key=lambda rf: rf.name),
            )
        )
    logger.debug("Scanned %d sessions in %s", len(sessions), recording_dir)
    return sessions


def get_session(recording_dir: str, session_name: str) -> Optional[Session]:
    for session in list_sessions(recording_dir):
        if session.name == session_name:
            return session
    return None


def delete_file(recording_dir: str, session_name: str, file_name: str) -> None:
    path = resolve_within(Path(recording_dir), f"{session_name}/{file_name}")
    path.unlink()
    logger.info("Deleted file: %s", path)


def delete_session(recording_dir: str, session_name: str) -> None:
    path = resolve_within(Path(recording_dir), session_name)
    shutil.rmtree(path)
    logger.info("Deleted session: %s", path)


def disk_usage(recording_dir: str) -> tuple[int, int]:
    usage = shutil.disk_usage(recording_dir)
    return usage.free, usage.total


class _ChunkBuffer(io.RawIOBase):
    def __init__(self) -> None:
        self._chunks: list[bytes] = []

    def writable(self) -> bool:
        return True

    def write(self, data: bytes) -> int:
        self._chunks.append(bytes(data))
        return len(data)

    def take(self) -> bytes:
        data = b"".join(self._chunks)
        self._chunks.clear()
        return data


def stream_session_zip(recording_dir: str, session_name: str) -> Iterator[bytes]:
    session_dir = resolve_within(Path(recording_dir), session_name)
    buffer = _ChunkBuffer()
    with zipfile.ZipFile(buffer, mode="w", compression=zipfile.ZIP_STORED) as zip_file:
        for path in sorted(session_dir.iterdir()):
            if not path.is_file() or _file_kind(path) is None:
                continue
            with path.open("rb") as source, zip_file.open(path.name, mode="w") as dest:
                while chunk := source.read(1024 * 1024):
                    dest.write(chunk)
                    yield buffer.take()
            yield buffer.take()
    yield buffer.take()
    logger.info("Streamed zip for session: %s", session_dir)
