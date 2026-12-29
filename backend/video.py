"""Gets the caption, the subtitles and some still images of a video."""

import json
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from backend.config import Settings

_SITES = re.compile(
    r"(^|\.)(tiktok\.com|youtube\.com|youtu\.be|instagram\.com|facebook\.com|fb\.watch|"
    r"vimeo\.com|dailymotion\.com|threads\.net|threads\.com|snapchat\.com)$"
)
MAX_SECONDS = 20 * 60
MAX_BYTES = 90_000_000
FRAMES = 12


class VideoError(Exception):
    pass


@dataclass
class Video:
    title: str = ""
    caption: str = ""
    subtitles: str = ""
    image_url: str | None = None
    seconds: float = 0
    links: list[str] = field(default_factory=list)


def is_video_site(url: str) -> bool:
    return bool(_SITES.search((urlsplit(url).hostname or "").lower()))


class Downloader:
    """One link. Use it as a context manager: the files are gone afterwards."""

    def __init__(self, url: str, settings: Settings):
        self._url, self._settings = url, settings

    def __enter__(self) -> "Downloader":
        self._folder = Path(tempfile.mkdtemp(prefix="video-"))
        return self

    def __exit__(self, *_: object) -> None:
        shutil.rmtree(self._folder, ignore_errors=True)

    def _options(self, **more: object) -> dict:
        options = {
            "quiet": True,
            "no_warnings": True,
            "noprogress": True,
            "noplaylist": True,
            "playlist_items": "1",
            "socket_timeout": 25,
            "retries": 2,
            "cachedir": False,
            "ignore_no_formats_error": True,  # a photo post still has its caption
            **more,
        }
        if self._settings.cookies_file.is_file():
            # A copy, because yt-dlp writes to the file.
            copy = self._folder / "cookies.txt"
            shutil.copy(self._settings.cookies_file, copy)
            options["cookiefile"] = str(copy)
        return options

    def details(self) -> Video:
        import yt_dlp

        try:
            with yt_dlp.YoutubeDL(self._options(skip_download=True)) as ydl:
                info = ydl.extract_info(self._url, download=False) or {}
                if info.get("entries"):
                    info = next(iter(info["entries"])) or info
                subtitles = self._subtitles(ydl, info)
        except yt_dlp.utils.DownloadError as error:
            raise VideoError(_reason(str(error))) from None
        return Video(
            title=info.get("title") or "",
            caption=info.get("description") or "",
            subtitles=subtitles,
            image_url=info.get("thumbnail"),
            seconds=info.get("duration") or 0,
            links=re.findall(r"https?://[^\s)\]>\"']+", info.get("description") or ""),
        )

    def _subtitles(self, ydl: object, info: dict) -> str:
        original = info.get("language") or ""
        for source in (info.get("subtitles") or {}, info.get("automatic_captions") or {}):
            languages = sorted(
                (name for name in source if name != "live_chat"),
                # What was really said comes before translations.
                key=lambda n: (not n.endswith("-orig"), n != original, n[:2] not in ("nl", "en"), n),
            )
            for track in source[languages[0]] if languages else []:
                if track.get("ext") not in ("json3", "vtt", "srt") or not track.get("url"):
                    continue
                try:
                    raw = ydl.urlopen(track["url"]).read(3_000_000).decode("utf-8", "replace")
                except Exception:  # subtitles are a bonus
                    continue
                if text := subtitle_text(raw):
                    return text
        return ""

    def frames(self, seconds: float) -> list[bytes]:
        """Stills spread over the video, for recipes that are only shown on screen."""
        import yt_dlp

        if seconds > MAX_SECONDS:
            return []
        options = self._options(
            format="bv*[height<=720][height>=360]/b[height<=720]/wv*/w",
            outtmpl=str(self._folder / "video.%(ext)s"),
            max_filesize=MAX_BYTES,
        )
        try:
            with yt_dlp.YoutubeDL(options) as ydl:
                ydl.extract_info(self._url)
        except yt_dlp.utils.DownloadError:
            return []
        files = [f for f in self._folder.glob("video.*") if not f.name.endswith(".part")]
        if not files:
            return []
        return take_frames(files[0], self._folder, seconds or _length(files[0]))


def _length(video: Path) -> float:
    """For sites that do not say how long a video is."""
    command = ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0"]
    try:
        found = subprocess.run([*command, str(video)], timeout=30, capture_output=True, text=True)
        return float(found.stdout.strip())
    except (subprocess.SubprocessError, OSError, ValueError):
        return 60


def take_frames(video: Path, folder: Path, seconds: float) -> list[bytes]:
    try:
        subprocess.run(
            ["ffmpeg", "-nostdin", "-v", "error", "-i", str(video),
             "-vf", f"fps={FRAMES}/{seconds:.2f},scale='min(900,iw)':-2", "-frames:v", str(FRAMES),
             "-q:v", "4", str(folder / "frame-%02d.jpg")],
            check=True, timeout=120, capture_output=True,
        )  # fmt: skip
    except (subprocess.SubprocessError, OSError):
        return []
    return [f.read_bytes() for f in sorted(folder.glob("frame-*.jpg"))]


def subtitle_text(raw: str) -> str:
    if raw.lstrip().startswith("{"):
        try:
            events = json.loads(raw).get("events", [])
        except ValueError:
            return ""
        lines = ["".join(s.get("utf8", "") for s in e.get("segs", [])) for e in events]
    else:
        lines = [
            re.sub(r"<[^>]+>", "", line)
            for line in raw.splitlines()
            if "-->" not in line
            and not re.match(r"^(WEBVTT|NOTE|STYLE|Kind:|Language:|\d+\s*$)", line)
        ]
    spoken: list[str] = []
    for line in lines:
        line = re.sub(r"\s+", " ", line).strip()
        if line and (not spoken or line != spoken[-1]):  # rolling captions repeat themselves
            spoken.append(line)
    return " ".join(spoken)


def _reason(message: str) -> str:
    lowered = message.lower()
    if any(w in lowered for w in ("log in", "login", "cookies", "sign in", "private", "rate-limit")):
        return "video_needs_login"
    if any(w in lowered for w in ("not available", "removed", "unavailable", "404")):
        return "video_gone"
    return "video_failed"
