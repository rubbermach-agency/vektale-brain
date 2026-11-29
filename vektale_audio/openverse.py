"""Explicit, bounded Openverse audio discovery and retrieval.

No network access occurs unless ``connected_opt_in=True`` is supplied. Search
returns metadata only; media is fetched only by an explicit ``download`` call.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import threading
import time
from typing import Any
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

API_URL = "https://api.openverse.org/v1/audio/"
API_BYTES = 512 * 1024
MEDIA_BYTES = 12 * 1024 * 1024
MAX_DURATION = 8.0
MAX_CACHE_BYTES = 64 * 1024 * 1024
MAX_RESULTS = 10
_LICENSES = {
    "https://creativecommons.org/publicdomain/zero/1.0/": "CC0",
    "https://creativecommons.org/licenses/by/4.0/": "CC-BY-4.0",
    "https://creativecommons.org/licenses/by/3.0/": "CC-BY-3.0",
    "https://creativecommons.org/licenses/by-sa/4.0/": "CC-BY-SA-4.0",
    "https://creativecommons.org/licenses/by-sa/3.0/": "CC-BY-SA-3.0",
}


def _plain(value: Any, limit: int = 300) -> str:
    if not isinstance(value, str):
        return ""
    return " ".join(value.replace("\x00", " ").split())[:limit]


def _license(url: str) -> str:
    if not isinstance(url, str):
        return ""
    if url in _LICENSES:
        return _LICENSES[url]
    p = urlsplit(url)
    if p.scheme != "https" or p.hostname != "creativecommons.org" or p.query or p.fragment:
        return ""
    m = re.match(r"^/(publicdomain/zero/1\.0|licenses/(by|by-sa)/(1\.0|2\.0|2\.5|3\.0|4\.0))(?:/[a-z]{2}(?:/deed\.[a-z_-]+)?)?/?$", p.path)
    if not m:
        return ""
    return "CC0" if m.group(1).startswith("publicdomain") else f"CC-{m.group(2).upper()}-{m.group(3)}"


@dataclass(frozen=True)
class AudioCandidate:
    id: str
    title: str
    creator: str
    duration: float
    source_url: str
    download_url: str
    license: str
    license_url: str
    provider: str = "openverse"


@dataclass(frozen=True)
class RetrievedAudio:
    candidate: AudioCandidate
    path: str
    sha256: str
    size: int
    validation: str


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("redirect refused")


class OpenverseAudio:
    """Wikimedia-only Openverse client with explicit opt-in and bounded cache."""

    def __init__(self, cache_dir: str | Path, *, connected_opt_in: bool = False,
                 offline: bool = False, user_agent: str = "",
                 max_cache_bytes: int = MAX_CACHE_BYTES):
        if (isinstance(max_cache_bytes, bool) or not isinstance(max_cache_bytes, int)
                or not 1 <= max_cache_bytes <= MAX_CACHE_BYTES):
            raise ValueError(f"max_cache_bytes must be between 1 and {MAX_CACHE_BYTES}")
        if connected_opt_in and not offline and (len(user_agent) < 12 or not any(x in user_agent for x in ("@", "https://"))):
            raise ValueError("connected opt-in requires identifying User-Agent with contact")
        self.root = Path(cache_dir).resolve()
        self.enabled = bool(connected_opt_in)
        self.offline = bool(offline)
        self.user_agent = user_agent
        self.max_cache_bytes = max_cache_bytes
        self._opener = build_opener(_NoRedirect())
        self._lock = threading.Lock()
        self._next = 0.0

    @staticmethod
    def _validate_url(url: str, *, media: bool) -> None:
        p = urlsplit(url)
        host = p.hostname
        allowed = {"upload.wikimedia.org"} if media else {"api.openverse.org", "commons.wikimedia.org"}
        if (p.scheme != "https" or host not in allowed or p.port not in (None, 443)
                or p.username or p.password or not p.path.startswith("/")):
            raise ValueError("URL not allowlisted")

    def _fetch(self, url: str, cap: int, *, media: bool = False) -> tuple[bytes, str]:
        if not self.enabled or self.offline:
            raise ValueError("network disabled")
        self._validate_url(url, media=media)
        req = Request(url, headers={"User-Agent": self.user_agent,
                                   "Accept": "audio/*,application/octet-stream" if media else "application/json",
                                   "Accept-Encoding": "identity"})
        with self._lock:
            time.sleep(max(0.0, self._next - time.monotonic()))
            self._next = time.monotonic() + 3.1
            try:
                with self._opener.open(req, timeout=15) as response:
                    if response.headers.get("Content-Encoding", "identity") != "identity":
                        raise ValueError("encoded response refused")
                    length = response.headers.get("Content-Length")
                    if length and (not length.isdigit() or int(length) > cap):
                        raise ValueError("response too large")
                    data = response.read(cap + 1)
                    if len(data) > cap:
                        raise ValueError("response too large")
                    return data, response.headers.get_content_type()
            except HTTPError as exc:
                if exc.code in (429, 503):
                    delay = exc.headers.get("Retry-After", "60")
                    self._next = time.monotonic() + max(60, int(delay) if delay.isdigit() else 86400)
                raise

    def search(self, query: str, *, limit: int = 5) -> list[AudioCandidate]:
        """Search metadata only, returning eligible candidates without downloading."""
        query = _plain(query, 160)
        if not query:
            raise ValueError("query must not be empty")
        if not 1 <= limit <= MAX_RESULTS:
            raise ValueError(f"limit must be 1..{MAX_RESULTS}")
        key = hashlib.sha256((query.casefold() + f"\0{limit}").encode()).hexdigest()
        index = self.root / ("search-" + key + ".json")
        cached = self._read_search_cache(index)
        if cached is not None:
            return cached[:limit]
        if not self.enabled or self.offline:
            return []
        url = API_URL + "?" + urlencode({"q": query, "source": "wikimedia_audio", "page_size": limit,
                                         "license": "cc0,by,by-sa", "mature": "false"})
        data, mime = self._fetch(url, API_BYTES)
        if mime != "application/json":
            raise ValueError("expected JSON")
        payload = json.loads(data)
        rows = payload.get("results", [])
        result = []
        for row in rows[:limit]:
            if not isinstance(row, dict) or row.get("mature") or row.get("source") != "wikimedia_audio":
                continue
            lic_url = row.get("license_url", "")
            lic = _license(lic_url)
            duration = row.get("duration")
            if isinstance(duration, int) and not isinstance(duration, bool) and duration >= 100:
                # Openverse REST API reports audio duration in milliseconds.
                duration = duration / 1000.0
            source, media = row.get("foreign_landing_url", ""), row.get("url", "")
            if (not lic or not isinstance(duration, (int, float)) or isinstance(duration, bool)
                    or not math.isfinite(duration) or duration <= 0 or duration > MAX_DURATION):
                continue
            try:
                self._validate_url(media, media=True)
                self._validate_url(source, media=False)
            except (ValueError, TypeError):
                continue
            title, creator = _plain(row.get("title")), _plain(row.get("creator"))
            if not title or not creator:
                continue
            ident = hashlib.sha256(media.encode()).hexdigest()
            result.append(AudioCandidate(ident, title, creator, float(duration), source, media, lic, lic_url))
        self._write_cache(index, json.dumps([asdict(x) for x in result], ensure_ascii=True).encode())
        return result

    def download(self, candidate: AudioCandidate) -> RetrievedAudio:
        """Fetch exactly the supplied eligible candidate and cache verified bytes."""
        self._validate_candidate(candidate)
        destination = self.root / (candidate.id + ".audio")
        if destination.exists():
            result = self._cached_media(candidate, destination)
            if result:
                return result
        if not self.enabled or self.offline:
            raise ValueError("audio is not cached and network is disabled")
        data, mime = self._fetch(candidate.download_url, MEDIA_BYTES, media=True)
        if not data:
            raise ValueError("empty audio response")
        # MIME is advisory; decoder validation is preferred, but unavailable tools
        # preserve bounded original bytes without pretending validation occurred.
        validation = self._validate_audio(data, mime)
        digest = hashlib.sha256(data).hexdigest()
        self._write_cache(destination, data)
        return RetrievedAudio(candidate, destination.name, digest, len(data), validation)

    def _validate_candidate(self, c: AudioCandidate) -> None:
        if not isinstance(c, AudioCandidate) or c.provider != "openverse" or c.license not in _LICENSES.values():
            raise ValueError("candidate is not eligible")
        if not math.isfinite(c.duration) or not 0 < c.duration <= MAX_DURATION or _license(c.license_url) != c.license:
            raise ValueError("candidate metadata rejected")
        self._validate_url(c.download_url, media=True)
        self._validate_url(c.source_url, media=False)
        if c.id != hashlib.sha256(c.download_url.encode()).hexdigest():
            raise ValueError("candidate id mismatch")

    @staticmethod
    def _validate_audio(data: bytes, mime: str) -> str:
        ffprobe, ffmpeg = shutil.which("ffprobe"), shutil.which("ffmpeg")
        if ffprobe:
            with tempfile.NamedTemporaryFile(suffix=".audio", delete=False) as f:
                f.write(data)
                f.flush()
                tmp_name = f.name
            try:
                p = subprocess.run([ffprobe, "-v", "error", "-show_entries", "format=duration", "-of", "default=nw=1:nk=1", tmp_name],
                                   capture_output=True, text=True, timeout=10, check=False)
            finally:
                Path(tmp_name).unlink(missing_ok=True)
            try:
                duration = float(p.stdout.strip())
            except ValueError:
                raise ValueError("ffprobe rejected audio") from None
            if p.returncode or not math.isfinite(duration) or duration <= 0 or duration > MAX_DURATION:
                raise ValueError("audio duration rejected")
            return "ffprobe"
        # Without a decoder, retain the original only when it has a recognizable
        # audio MIME or common audio container signature. Never transcode blindly.
        signatures = (b"RIFF", b"OggS", b"fLaC", b"ID3", b"\xff\xfb", b"\xff\xf3", b"\xff\xf2")
        if not (mime.startswith("audio/") or data.startswith(signatures)):
            raise ValueError("audio validation unavailable and content is not recognizable")
        return "preserved-unvalidated" if not ffmpeg else "preserved-unvalidated"

    def _cached_media(self, c: AudioCandidate, path: Path) -> RetrievedAudio | None:
        try:
            if path.is_symlink() or path.stat().st_size > MEDIA_BYTES:
                return None
            data = path.read_bytes()
            return RetrievedAudio(c, path.name, hashlib.sha256(data).hexdigest(), len(data), "cached-preserved")
        except OSError:
            return None

    def _read_search_cache(self, path: Path) -> list[AudioCandidate] | None:
        try:
            if path.is_symlink() or path.stat().st_size > 32 * 1024:
                return None
            rows = json.loads(path.read_text("utf-8"))
            result = [AudioCandidate(**row) for row in rows]
            for item in result:
                self._validate_candidate(item)
            return result
        except (OSError, ValueError, TypeError, KeyError):
            return None

    def _write_cache(self, path: Path, data: bytes) -> None:
        if len(data) > self.max_cache_bytes:
            raise ValueError("cache entry exceeds configured limit")
        self.root.mkdir(parents=True, exist_ok=True)
        if path.is_symlink():
            raise ValueError("symlink cache entry")
        # Enforce a total cache bound before adding, evicting oldest regular files.
        entries = sorted((p for p in self.root.iterdir() if p.is_file() and not p.is_symlink() and p != path), key=lambda p: p.stat().st_mtime)
        total = sum(p.stat().st_size for p in entries)
        for old in entries:
            if total + len(data) <= self.max_cache_bytes:
                break
            size = old.stat().st_size
            old.unlink()
            total -= size
        if total + len(data) > self.max_cache_bytes:
            raise ValueError("cache capacity exceeded")
        tmp = path.with_name(path.name + ".tmp")
        if tmp.is_symlink():
            raise ValueError("symlink cache temporary")
        tmp.write_bytes(data)
        os.replace(tmp, path)

__all__ = ["AudioCandidate", "RetrievedAudio", "OpenverseAudio", "API_URL", "MAX_DURATION", "MEDIA_BYTES", "MAX_CACHE_BYTES"]
