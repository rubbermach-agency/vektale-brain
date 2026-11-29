"""Opt-in, lexical image retrieval. No inference or automatic Scene IR insertion.

Contract: ImageRetriever.resolve(VisualRequirement(...)) returns Selection.
Local ``filled`` ids use asset_library.expand, ``svg`` ids use svg_library.render_group.
``raster`` assets are cache-relative PNGs for an explicitly raster-capable consumer,
not renderer-ready paths. Persist attribution alongside exports. Remote metadata is
plain untrusted display text, never instructions or markup. Licenses are provider
claims, not a warranty. Only CC0, CC BY and CC BY-SA are accepted, never NC/ND.

Official docs checked 2026-11-27:
https://api.openverse.org/v1/ (anonymous throttles, no scraping/pagination)
https://docs.openverse.org/terms_of_service.html
https://www.mediawiki.org/wiki/API:Imageinfo (HTML extmetadata, few results)
https://www.mediawiki.org/wiki/API:Etiquette (serial GET, User-Agent, maxlag)
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
from html import unescape
import hashlib
import io
import json
from pathlib import Path
import re
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener
import warnings

from . import asset_library, svg_library

MAX_BYTES = 5_000_000
MAX_PIXELS = 8_000_000
API_BYTES = 500_000


def plain(value: object) -> str:
    text = re.sub(r"<[^>]*>", " ", unescape(str(value)))
    return " ".join(re.sub(r"[\x00-\x1f\x7f]", " ", text).split())[:500]


def words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


@dataclass(frozen=True)
class VisualRequirement:
    subject: str
    required_terms: tuple[str, ...] = ()
    excluded_terms: tuple[str, ...] = ()
    min_width: int = 128
    min_height: int = 128
    allow_raster: bool = False

    def __post_init__(self):
        if not isinstance(self.subject, str) or not words(self.subject) or len(self.subject) > 200:
            raise ValueError("subject must be a short explicit visual object")
        if not isinstance(self.allow_raster, bool):
            raise ValueError("allow_raster must be boolean")
        for terms in (self.required_terms, self.excluded_terms):
            if not isinstance(terms, (list, tuple)) or len(terms) > 12 or any(not isinstance(t, str) or len(t) > 80 for t in terms):
                raise ValueError("terms must be bounded lists of text")
        if not 1 <= self.min_width <= 4096 or not 1 <= self.min_height <= 4096:
            raise ValueError("invalid image dimensions")


@dataclass(frozen=True)
class ImageAsset:
    kind: str
    id: str
    title: str
    path: str = ""
    source_url: str = ""
    download_url: str = ""
    license: str = ""
    license_url: str = ""
    attribution: str = ""
    sha256: str = ""
    original_sha256: str = ""
    width: int = 0
    height: int = 0
    provider: str = ""
    description: str = ""
    tags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Selection:
    asset: ImageAsset | None
    status: str
    warnings: tuple[str, ...] = ()


def suitable(req: VisualRequirement, title: str) -> bool:
    tokens = words(title)
    # Explicit object terms are mandatory. No vague best-score substitution.
    needed = words(req.subject) | set().union(*(words(t) for t in req.required_terms))
    excluded = set().union(*(words(t) for t in req.excluded_terms))
    return needed <= tokens and not bool(excluded & tokens)


def license_info(url: str) -> str:
    p = urlsplit(url)
    if p.scheme != "https" or p.hostname != "creativecommons.org" or p.query or p.fragment:
        return ""
    match = re.fullmatch(r"/(licenses/(by|by-sa)/(1\.0|2\.0|2\.5|3\.0|4\.0)|publicdomain/zero/1\.0)/?", p.path)
    if not match:
        return ""
    return "CC0-1.0" if "publicdomain" in p.path else "CC-" + match[2].upper() + "-" + match[3]


class _NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise ValueError("redirect refused")


class ImageRetriever:
    """One serial client. Network is disabled unless enabled=True and offline=False.

    user_agent must identify a real application and contact. No auth, payments,
    proxies, retries or alternate endpoints on access denial. Downloads deliberately
    allow only upload.wikimedia.org, including Openverse's Wikimedia results.
    Cache is data only, checksum validated on every reuse. No pickle or remote SVG.
    """
    def __init__(self, cache_dir: str | Path, *, enabled: bool = False,
                 offline: bool = False, user_agent: str = "", provider: str = "commons"):
        if provider not in {"commons", "openverse"}:
            raise ValueError("unknown provider")
        if enabled and not offline and (len(user_agent) < 12 or not any(x in user_agent for x in ("@", "https://"))):
            raise ValueError("network requires identifying User-Agent with contact")
        self.root = Path(cache_dir).resolve()
        self.enabled, self.offline = enabled, offline
        self.user_agent, self.provider = user_agent, provider
        self._lock = threading.Lock()
        self._next = 0.0
        self._opener = build_opener(_NoRedirect())

    def _fetch(self, url: str, cap: int, media: bool = False) -> tuple[bytes, str]:
        if not self.enabled or self.offline:
            raise ValueError("network disabled")
        p = urlsplit(url)
        allowed = {"upload.wikimedia.org"} if media else {"commons.wikimedia.org", "api.openverse.org"}
        if p.scheme != "https" or p.hostname not in allowed or p.port not in (None, 443) or p.username or p.password:
            raise ValueError("URL not allowlisted")
        with self._lock:
            time.sleep(max(0, self._next - time.monotonic()))
            self._next = time.monotonic() + 3.1
            try:
                request = Request(url, headers={"User-Agent": self.user_agent, "Accept": "image/png,image/jpeg" if media else "application/json", "Accept-Encoding": "identity"})
                with self._opener.open(request, timeout=15) as response:
                    if response.headers.get("Content-Encoding", "identity") != "identity":
                        raise ValueError("encoded response refused")
                    if int(response.headers.get("Content-Length", "0")) > cap:
                        raise ValueError("response too large")
                    data = response.read(cap + 1)
                    if len(data) > cap:
                        raise ValueError("response too large")
                    return data, response.headers.get_content_type()
            except HTTPError as exc:
                if exc.code in (429, 503):
                    # Never retry within this operation. Respect server delay for future calls.
                    delay = exc.headers.get("Retry-After", "60")
                    self._next = time.monotonic() + max(60, int(delay) if delay.isdigit() else 86400)
                raise

    def search(self, req: VisualRequirement, *, require_title_match: bool = True) -> list[ImageAsset]:
        """Search provider metadata. Generic visual retrieval stays exact by default.

        Contextual meme search may opt out of the all-terms-in-title rule because
        Openverse ranks against multiple indexed fields. It still requires an
        actual query-token match in title/description/tags before a result is kept.
        """
        if type(require_title_match) is not bool:
            raise ValueError("require_title_match must be boolean")
        if self.provider == "openverse":
            url = "https://api.openverse.org/v1/images/?" + urlencode({"q": req.subject, "source": "wikimedia", "page_size": 5, "license": "cc0,by,by-sa", "mature": "false"})
        else:
            url = "https://commons.wikimedia.org/w/api.php?" + urlencode({"action": "query", "format": "json", "generator": "search", "gsrsearch": req.subject, "gsrnamespace": 6, "gsrlimit": 5, "prop": "imageinfo", "iiprop": "url|size|mime|extmetadata|badfile", "iiurlwidth": 1024, "iiextmetadatafilter": "LicenseUrl|Artist|ImageDescription|LicenseShortName", "maxlag": 5})
        data, mime = self._fetch(url, API_BYTES)
        if mime != "application/json":
            raise ValueError("expected JSON")
        payload = json.loads(data)
        if "error" in payload:
            raise ValueError("provider rejected search")
        out = []
        if self.provider == "openverse":
            rows = payload.get("results", [])
        else:
            rows = list(payload.get("query", {}).get("pages", {}).values())
        for row in rows[:5]:
            if self.provider == "openverse":
                if row.get("mature"):
                    continue
                title, author = plain(row.get("title", "")), plain(row.get("creator", ""))
                description = plain(row.get("description", ""))
                raw_tags = row.get("tags", [])
                tags = tuple(plain(item.get("name", "") if isinstance(item, dict) else item)
                             for item in raw_tags[:24] if isinstance(item, (str, dict))) if isinstance(raw_tags, list) else ()
                download, source, lic_url = row.get("url", ""), row.get("foreign_landing_url", ""), row.get("license_url", "")
                width, height = row.get("width", 0), row.get("height", 0)
            else:
                info = (row.get("imageinfo") or [{}])[0]
                if info.get("badfile") or info.get("filehidden") or info.get("mime") not in {"image/png", "image/jpeg"}:
                    continue
                meta = info.get("extmetadata", {})
                val = lambda key: plain(meta.get(key, {}).get("value", ""))
                title, author = plain(row.get("title", "").removeprefix("File:")), val("Artist")
                description, tags = val("ImageDescription"), ()
                download, source, lic_url = info.get("thumburl", info.get("url", "")), info.get("descriptionurl", ""), val("LicenseUrl")
                width, height = info.get("thumbwidth", info.get("width", 0)), info.get("thumbheight", info.get("height", 0))
            lic = license_info(lic_url)
            searchable = " ".join((title, description, *tags))
            matched = bool(words(req.subject) & words(searchable))
            if (not lic or not author or (require_title_match and not suitable(req, title))
                    or (not require_title_match and not matched)
                    or not isinstance(width, int) or not isinstance(height, int)):
                continue
            if width < req.min_width or height < req.min_height:
                continue
            if any(urlsplit(u).scheme != "https" or urlsplit(u).username or urlsplit(u).password or urlsplit(u).port not in (None, 443) for u in (download, source)):
                continue
            if urlsplit(download).hostname != "upload.wikimedia.org" or urlsplit(source).hostname != "commons.wikimedia.org":
                continue
            ident = hashlib.sha256(download.encode()).hexdigest()
            out.append(ImageAsset("raster", ident, title, source_url=source, download_url=download, license=lic, license_url=lic_url, attribution=f"{title} by {author} ({lic}). {source}", width=width, height=height, provider=self.provider, description=description, tags=tags))
        return sorted(out, key=lambda a: (-len(words(req.subject) & words(" ".join((a.title, a.description, *a.tags)))), a.id))

    def _download(self, asset: ImageAsset) -> ImageAsset:
        from PIL import Image
        data, mime = self._fetch(asset.download_url, MAX_BYTES, True)
        if mime not in {"image/png", "image/jpeg"}:
            raise ValueError("unsupported content type")
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(io.BytesIO(data)) as im:
                if im.format not in {"PNG", "JPEG"} or im.width * im.height > MAX_PIXELS or getattr(im, "n_frames", 1) != 1:
                    raise ValueError("unsupported or oversized image")
                if (im.format == "PNG") != (mime == "image/png"):
                    raise ValueError("content type mismatch")
                im.verify()
            with Image.open(io.BytesIO(data)) as im:
                im.load()
                clean = im.convert("RGBA")
                output = io.BytesIO()
                clean.save(output, format="PNG")
                encoded = output.getvalue()
                width, height = clean.size
        if len(encoded) > MAX_BYTES:
            raise ValueError("sanitized image exceeds byte limit")
        digest = hashlib.sha256(encoded).hexdigest()
        result = ImageAsset(**{**asdict(asset), "path": digest + ".png", "sha256": digest, "original_sha256": hashlib.sha256(data).hexdigest(), "width": width, "height": height})
        self.root.mkdir(parents=True, exist_ok=True)
        destination = self.root / result.path
        if destination.is_symlink():
            raise ValueError("symlink cache entry")
        destination.write_bytes(encoded)
        return result

    def _key(self, req: VisualRequirement) -> Path:
        key = hashlib.sha256(json.dumps(asdict(req), sort_keys=True).encode()).hexdigest()
        return self.root / (key + ".json")

    def _cached(self, req: VisualRequirement) -> ImageAsset | None:
        index = self._key(req)
        try:
            if index.is_symlink() or index.stat().st_size > 16000:
                return None
            asset = ImageAsset(**json.loads(index.read_text("utf-8")))
            if not re.fullmatch(r"[a-f0-9]{64}\.png", asset.path) or asset.path != asset.sha256 + ".png":
                return None
            path = self.root / asset.path
            if path.is_symlink() or path.stat().st_size > MAX_BYTES:
                return None
            if hashlib.sha256(path.read_bytes()).hexdigest() != asset.sha256 or not license_info(asset.license_url) or not suitable(req, asset.title):
                return None
            return asset
        except (OSError, ValueError, TypeError):
            return None

    def resolve_story(self, objects: list[dict]) -> dict[str, Selection]:
        """Resolve explicit storyboard visual objects, never narration as a search query.

        Each object is {'id': stable_id, 'subject': concrete_noun_phrase,
        'required_terms': [...], 'excluded_terms': [...], 'allow_raster': bool}.
        At most 12 unique objects per call, sharing local/cache-first behavior.
        Unknown fields and duplicate ids fail before making any network requests.
        """
        if not isinstance(objects, list) or len(objects) > 12:
            raise ValueError("story must contain at most 12 visual objects")
        planned = {}
        for obj in objects:
            if not isinstance(obj, dict):
                raise ValueError("visual object must be a mapping")
            row = dict(obj)
            ident = row.pop("id", "")
            if not isinstance(ident, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", ident) or ident in planned:
                raise ValueError("visual object ids must be unique and safe")
            planned[ident] = VisualRequirement(**row)
        return {ident: self.resolve(req) for ident, req in planned.items()}

    def resolve(self, req: VisualRequirement) -> Selection:
        for entry in asset_library.assets():
            title = " ".join([entry["name"], entry["id"].replace("_", " "), *entry["synonyms"]])
            if suitable(req, title):
                return Selection(ImageAsset("filled", entry["id"], entry["name"], license="MIT", attribution=entry["attribution"], source_url=entry["source_url"]), "local")
        for entry in svg_library.assets():
            if suitable(req, entry.name.replace("-", " ") + " " + " ".join(entry.tags)):
                return Selection(ImageAsset("svg", entry.id, entry.name, license="MIT", attribution=svg_library.attribution()), "local")
        if not req.allow_raster:
            return Selection(None, "unmatched", ("Raster consumption not opted in",))
        cached = self._cached(req)
        if cached:
            return Selection(cached, "cached")
        if not self.enabled or self.offline:
            return Selection(None, "offline")
        try:
            for candidate in self.search(req):
                try:
                    asset = self._download(candidate)
                except Exception as exc:
                    # Pillow's bomb errors are not ValueError/OSError subclasses.
                    if type(exc).__module__.startswith("PIL."):
                        raise ValueError("unsafe image rejected by decoder") from exc
                    raise
                if asset.width < req.min_width or asset.height < req.min_height:
                    continue
                index = self._key(req)
                if index.is_symlink():
                    raise ValueError("symlink cache index")
                index.write_text(json.dumps(asdict(asset), ensure_ascii=True), "utf-8")
                return Selection(asset, "downloaded", ("Provider metadata is untrusted. Retain attribution and verify suitability before publication.",))
            return Selection(None, "unmatched")
        except (OSError, ValueError, TypeError, KeyError, AttributeError, ImportError) as exc:
            return Selection(None, "unavailable", (plain(type(exc).__name__),))
