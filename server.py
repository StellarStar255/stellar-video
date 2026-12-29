import renames, subtitles
from contextlib import contextmanager
import hmac
import hashlib, math, os, re, sqlite3, subprocess, threading, time
from functools import lru_cache
from pathlib import Path
from typing import Literal
from urllib.parse import urlencode
from fastapi import Body, FastAPI, HTTPException, Response, Request, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware
from pydantic import BaseModel, Field

app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
app.add_middleware(
    TrustedHostMiddleware,
    allowed_hosts=["localhost", "127.0.0.1", *os.getenv("HOSTS", "").split(",")],
)
roots = {
    p.name: p.resolve(strict=True) for p in map(Path, os.environ["MEDIA"].split(":"))
}
data = Path(os.environ.get("STATE", "data"))
data.mkdir(exist_ok=True)
ff = os.getenv("FFMPEG", "ffmpeg")
videos = set(
    ".mp4 .webm .mov .avi .mkv .m4v .mpg .mpeg .wmv .ts .mts .m2ts .flv .3gp .ogv .vob .rmvb".split()
)
subs = {".srt", ".vtt", ".ass"}
thumbs = threading.Semaphore(2)
encoder = threading.Semaphore(1)

secret = os.getenv("ACCESS_CODE", "")
if not secret.strip():
    raise RuntimeError("Set ACCESS_CODE")
ticket = hmac.digest(secret.encode(), b"stellar-session", "sha256").hex()


@app.post("/login")
def login(code: str = Body(embed=True)):
    if not hmac.compare_digest(code.encode(), secret.encode()):
        raise HTTPException(401)
    resp = Response(status_code=204)
    resp.set_cookie(
        "stellar", ticket, httponly=True, samesite="strict", max_age=60 * 60 * 24 * 90
    )
    return resp


@app.middleware("http")
async def private(request: Request, call_next):
    if (
        request.headers.get("sec-fetch-site") == "cross-site"
        and request.url.path != "/"
    ):
        return Response(status_code=403)
    if request.method == "POST" and request.headers.get("x-stellar") != "1":
        return Response(status_code=403)
    if request.url.path not in (
        "/",
        "/app.js",
        "/style.css",
        "/login",
    ) and not hmac.compare_digest(
        request.cookies.get("stellar", "").encode(), ticket.encode()
    ):
        return Response(status_code=401)
    resp = await call_next(request)
    resp.headers.update(
        {
            "X-Frame-Options": "DENY",
            "X-Content-Type-Options": "nosniff",
            "Cross-Origin-Resource-Policy": "same-origin",
            "Cache-Control": "private, no-cache",
        }
    )
    return resp


def valid(s):
    return (
        bool(s)
        and not s.startswith((".", "@", "#recycle", "#snapshot"))
        and "\x00" not in s
    )


def locate(path, extensions=videos):
    name, *parts = path.split("/")
    if name not in roots or not all(map(valid, parts)):
        raise HTTPException(404)
    p = roots[name]
    for part in parts:
        p /= part
        if p.is_symlink():
            raise HTTPException(404)
    if extensions is None:
        if p.is_dir():
            return p
    elif p.suffix.lower() in extensions and p.is_file():
        return p
    raise HTTPException(404)


@contextmanager
def db():
    con = sqlite3.connect(data / "library.sqlite")
    con.row_factory = sqlite3.Row
    try:
        with con:
            yield con
    finally:
        con.close()


with db() as c:
    c.execute(
        "CREATE TABLE IF NOT EXISTS choices(path TEXT PRIMARY KEY,audio INTEGER,main TEXT,second TEXT,delay REAL,font INTEGER)"
    )
    c.execute(
        "CREATE TABLE IF NOT EXISTS library(path TEXT PRIMARY KEY,pos REAL DEFAULT 0,duration REAL DEFAULT 0,seen REAL DEFAULT 0,star INTEGER DEFAULT 0)"
    )

    if not any(
        row["name"] == "frame_ms" for row in c.execute("PRAGMA table_info(library)")
    ):
        c.execute("ALTER TABLE library ADD COLUMN frame_ms INTEGER")


online_enabled = subtitles.attach(app, data, db, locate, renames.lock)
renames.attach(app, roots, db, locate, videos, subs, os.getenv("ALLOW_RENAME") == "1")


@app.get("/list")
def listing(path: str = "", mode: str = ""):
    with db() as c:
        rows = {
            r["path"]: dict(r)
            for r in c.execute("SELECT * FROM library ORDER BY seen DESC")
            if r["path"].split("/")[0] in roots
        }
    if mode:
        return [
            dict(r, name=Path(r["path"]).name)
            for r in rows.values()
            if r["star" if mode == "star" else "seen"]
        ]
    if not path:
        return [dict(name=n, path=n, folder=True) for n in roots]
    out = []
    try:
        for f in locate(path, None).iterdir():
            if not valid(f.name) or f.is_symlink():
                continue
            key = path + "/" + f.name
            if f.is_dir():
                out.append(dict(name=f.name, path=key, folder=True))
            elif f.suffix.lower() in videos and f.is_file():
                out.append(
                    {
                        **rows.get(key, {}),
                        "name": f.name,
                        "path": key,
                        "size": f.stat().st_size,
                    }
                )
    except OSError:
        raise HTTPException(403)
    return out


class Update(BaseModel):
    path: str
    pos: float = Field(0, ge=0, allow_inf_nan=False)
    duration: float = Field(0, ge=0, allow_inf_nan=False)
    star: bool | None = None
    frame_ms: int | None = Field(None, ge=0, le=604800000)


@app.post("/save")
def save(item: Update):
    with renames.lock, db() as c:
        locate(item.path)
        c.execute("INSERT OR IGNORE INTO library(path) VALUES(?)", (item.path,))
        if item.star is None:
            c.execute(
                "UPDATE library SET pos=?,duration=?,seen=?,frame_ms=? WHERE path=?",
                (item.pos, item.duration, time.time(), item.frame_ms, item.path),
            )
        else:
            c.execute("UPDATE library SET star=? WHERE path=?", (item.star, item.path))
    return True


@app.get("/stream")
def stream(path: str):
    p = locate(path)
    return FileResponse(
        p, media_type="video/webm" if p.suffix.lower() == ".webm" else "video/mp4"
    )


@app.get("/tracks")
def tracks(path: str):
    p = locate(path)
    return sorted(
        [
            str(Path(path).with_name(s.name))
            for s in p.parent.iterdir()
            if s.suffix.lower() in subs
            and s.name.casefold().startswith(p.stem.casefold() + ".")
            and not s.is_symlink()
            and s.is_file()
        ]
    )


@app.get("/subtitle")
def subtitle(path: str):
    p = locate(path, subs)
    if p.stat().st_size > 5000000:
        raise HTTPException(413)
    return FileResponse(p, media_type="text/plain")


def run(p, seek, args):
    try:
        return subprocess.run(
            [
                ff,
                "-nostdin",
                "-hide_banner",
                "-protocol_whitelist",
                "file,pipe",
                "-format_whitelist",
                "mov,matroska,webm,avi,asf,flv,mpeg,mpegts,ogg,rm,mov,mp4,m4a,3gp,3g2,mj2,matroska,webm",
                "-threads",
                "2",
                *seek,
                "-i",
                str(p),
                *args,
            ],
            capture_output=True,
            timeout=45,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise HTTPException(503)


def stamp(p):
    s = p.stat()
    return (p, s.st_size, s.st_mtime_ns)


def grab_frame(p, t, score=False):
    filters = "scale=360:202:force_original_aspect_ratio=decrease"
    if score:
        filters += ",format=yuv420p,blackframe=amount=0:threshold=42,signalstats,metadata=mode=print"
    result = run(
        p,
        ["-ss", f"{t:.3f}"] if t else [],
        ["-map", "0:V:0", "-frames:v", "1", "-vf", filters, "-f", "mjpeg", "pipe:1"],
    )
    if result.returncode or not result.stdout:
        return b"", 0
    if not score:
        return result.stdout, 0
    stats = dict()
    for name, val in re.findall(
        rb"lavfi\.\w+\.(pblack|YLOW|YHIGH|YAVG)=([.\d]+)", result.stderr
    ):
        stats.setdefault(name, float(val))
    if len(stats) != 4:
        return result.stdout, 1
    # Ignore small bright logos on black backgrounds and uniform fades.
    spread = stats[b"YHIGH"] - stats[b"YLOW"]
    quality = min(
        (100 - stats[b"pblack"]) / 38, spread / 46, (stats[b"YAVG"] - 16) / 30
    )
    return result.stdout, max(0, quality)


def length_or_none(key):
    try:
        return duration(key)
    except HTTPException:
        return None


def choose_cover(key):
    seconds = length_or_none(key)
    times = [seconds * r for r in (0.22, 0.45, 0.67, 0.32)] if seconds else [12, 3, 45]
    best, quality = b"", -1
    for t in times + [0]:
        frame, value = grab_frame(key[0], t, True)
        if frame and value > quality:
            best, quality = frame, value
            if value >= 1:
                break
    return best


@lru_cache(maxsize=128)
def watched_frame(key, ms):
    # Seek just before the presentation timestamp to tolerate rounding.
    frame, _ = grab_frame(key[0], max(0, ms - 1) / 1000)
    if not frame and ms:
        frame, _ = grab_frame(key[0], max(0, ms - 80) / 1000)
    return frame


@app.get("/thumb")
def thumb(
    path: str,
    t: int | None = Query(None, ge=0, le=604800),
    preview: int | None = Query(None, ge=1, le=9),
    frame_ms: int | None = Query(None, ge=0, le=604800000),
):
    p = locate(path)
    key = stamp(p)
    target = data / (
        "cover2-" + hashlib.sha256(repr(key).encode()).hexdigest() + ".jpg"
    )
    if frame_ms is not None and preview is None and t is None:
        with thumbs:
            frame = watched_frame(key, frame_ms)
        if frame:
            return Response(frame, media_type="image/jpeg")
    if t is None and preview is None and target.exists():
        return FileResponse(target)
    with thumbs:
        if preview is not None:
            seconds = length_or_none(key)
            t = seconds * preview / 10 if seconds else preview * 3
        if t is not None:
            frame, _ = grab_frame(p, t)
        else:
            if target.exists():
                return FileResponse(target)
            frame = choose_cover(key)
            if frame:
                tmp = target.with_suffix(f".{threading.get_ident()}.tmp")
                tmp.write_bytes(frame)
                tmp.replace(target)
        if not frame:
            raise HTTPException(422)
        return Response(frame, media_type="image/jpeg")


@lru_cache(maxsize=128)
def metadata(key):
    return run(key[0], [], []).stderr


# FFmpeg enumerates streams in input order. Use type-relative indexes in
# every mapping so attachment and video streams cannot shift a selection.
def media_tracks(p):
    info = metadata(stamp(p)).decode("utf-8", "replace")
    audio, subtitles = [], []
    for line in info.splitlines():
        match = re.match(
            r"^\s*Stream #\d+:\d+(?:\[[^\]]+\])?(?:\(([^)]*)\))?: (Audio|Subtitle): (\w+)",
            line,
        )
        if not match:
            continue
        lang, kind, codec = match.groups()
        items = audio if kind == "Audio" else subtitles
        item = dict(
            index=len(items),
            lang=lang or "und",
            codec=codec,
            default="(default)" in line,
        )
        if kind == "Audio":
            layout = re.search(r"\b\d+ Hz,\s*([^,]+)", line)
            if layout:
                raw = layout[1].split("(")[0].strip()
                item["layout"] = {"mono": "1.0", "stereo": "2.0"}.get(raw, raw)
        if kind == "Subtitle":
            item["text"] = codec in {
                "subrip",
                "srt",
                "ass",
                "ssa",
                "mov_text",
                "webvtt",
                "text",
                "microdvd",
                "sami",
                "realtext",
                "mpl2",
            }
        items.append(item)
    return audio, subtitles


@app.get("/audio-info")
def audio_info(path: str):
    audio, embedded = media_tracks(locate(path))
    with db() as c:
        shared = [
            dict(r)
            for r in c.execute("SELECT id,name FROM captions WHERE path=?", (path,))
        ]
        origin = c.execute(
            "SELECT origin FROM local_keys WHERE path=?", (path,)
        ).fetchone()
        row = c.execute(
            "SELECT audio,main,second,delay,font FROM choices WHERE path=?", (path,)
        ).fetchone()
    return dict(
        audioOffset=True,
        channelOutput=True,
        codecs=[a["codec"] for a in audio],
        audio=audio,
        embedded=embedded,
        external=tracks(path),
        shared=shared,
        online=online_enabled(),
        localKey=origin[0] if origin else path,
        choice=dict(row) if row else None,
    )


class Choice(BaseModel):
    path: str
    audio: int = Field(ge=0, le=1024)
    main: str = Field(max_length=4096)
    second: str = Field(max_length=4096)
    delay: float = Field(ge=-120, le=120, allow_inf_nan=False)
    font: int = Field(ge=12, le=60)


@app.post("/choice")
def choice(item: Choice):
    with renames.lock, db() as c:
        validate_audio(locate(item.path), item.audio)
        c.execute(
            "INSERT OR REPLACE INTO choices VALUES(?,?,?,?,?,?)",
            (item.path, item.audio, item.main, item.second, item.delay, item.font),
        )
    return True


def validate_audio(p, audio):
    if audio and audio >= len(media_tracks(p)[0]):
        raise HTTPException(404)


subtitle_slots = threading.Semaphore(2)


@lru_cache(maxsize=32)
def subtitle_window(key, index, start):
    # Include previous cues overlapping a window boundary and prefetch ahead.
    begin = max(start - 30, 0)
    with subtitle_slots:
        result = run(
            key[0],
            ["-ss", str(begin)],
            [
                "-map",
                f"0:s:{index}",
                "-t",
                "180",
                "-c:s",
                "webvtt",
                "-f",
                "webvtt",
                "pipe:1",
            ],
        )
    if result.returncode or len(result.stdout) > 5000000:
        raise HTTPException(422)
    return result.stdout


@app.get("/embedded")
def embedded(
    path: str,
    index: int = Query(ge=0),
    start: int = Query(0, ge=0, le=604800, multiple_of=120),
):
    p = locate(path)
    items = media_tracks(p)[1]
    if index >= len(items) or not items[index]["text"]:
        raise HTTPException(404)
    return Response(subtitle_window(stamp(p), index, start), media_type="text/vtt")


def duration(key):
    m = re.search(rb"Duration: (\d+):(\d+):([\d.]+)", metadata(key))
    if not m:
        raise HTTPException(422)
    h, m, s = map(float, m.groups())
    return min(604800, h * 3600 + m * 60 + s)


audio_workers = threading.Semaphore(2)


# Audio-only HLS remuxers concatenate AAC packets, even when their timestamps
# overlap. Round absolute boundaries, never each segment's duration in isolation.
AAC_RATE = 48_000
AAC_FRAME = 1024
SOUND_SECONDS = 12


Channel = Literal["auto", "stereo", "left", "right", "mono"]

# First downmix surround to stereo (including center dialogue), then route
# either side to BOTH ears or average the two without summing at full gain.
CHANNEL_FILTER = {
    "auto": "",
    "stereo": "aformat=channel_layouts=stereo,",
    "left": "aformat=channel_layouts=stereo,pan=stereo|c0=c0|c1=c0,",
    "right": "aformat=channel_layouts=stereo,pan=stereo|c0=c1|c1=c1,",
    "mono": "aformat=channel_layouts=stereo,pan=stereo|c0=0.5*c0+0.5*c1|c1=0.5*c0+0.5*c1,",
}


@app.get("/sound.m3u8")
def sound_playlist(
    path: str, audio: int = Query(ge=0),
    offset_ms: int = Query(0, ge=-2000, le=2000, multiple_of=10),
    channel: Channel = "auto",
):
    p = locate(path)
    validate_audio(p, audio)
    seconds = duration(stamp(p))
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        f"#EXT-X-TARGETDURATION:{SOUND_SECONDS}",
        "#EXT-X-PLAYLIST-TYPE:VOD",
    ]
    for start in range(0, math.ceil(seconds), SOUND_SECONDS):
        lines.extend(
            [
                f"#EXTINF:{min(SOUND_SECONDS, seconds - start):.3f},",
                "/sound.ts?" + urlencode(dict(path=path, audio=audio, start=start))
                + (f"&offset_ms={offset_ms}" if offset_ms else "")
                + (f"&channel={channel}" if channel != "auto" else ""),
            ]
        )
    return Response(
        "\n".join(lines + ["#EXT-X-ENDLIST", ""]),
        media_type="application/vnd.apple.mpegurl",
    )


def audio_boundary(seconds):
    return seconds * AAC_RATE // AAC_FRAME * AAC_FRAME


def aac_window(start, length, offset_ms=0, channel="auto"):
    first = audio_boundary(start)
    samples = audio_boundary(start + length) - first
    # Seek early enough to prime both the source decoder and the AAC encoder.
    # AAC overlaps adjacent frames. Encoding just the requested samples makes
    # the encoder mix silence into each boundary, even with perfect timestamps.
    # Fractional seeks get rounded in millisecond-timebase containers (MKV).
    # Keep the seek integral and do all subsecond trimming in sample units.
    # Positive offsets delay sound. Shift the source sample window on the
    # full movie timeline, never insert a fresh gap at each segment.
    shift = offset_ms * AAC_RATE // 1000
    seek = max(0, start - 1 - math.ceil(max(offset_ms, 0) / 1000))
    preroll = first - seek * AAC_RATE - shift
    pad = ""
    if preroll < 0:
        pad = f"adelay={-preroll}S:all=1,"
        preroll = 0
    elif shift < 0:
        pad = f"apad=pad_len={-shift},"
    context = 8 * AAC_FRAME
    warm = min(first, context)
    skip = 1 + warm // AAC_FRAME  # encoder delay plus the leading context
    stop = skip + samples // AAC_FRAME
    return seek, [
        "-af",
        f"aresample={AAC_RATE}:async=1:first_pts=0,{pad}"
        f"atrim=start_sample={preroll - warm}:end_sample={preroll + samples + context},"
        f"{CHANNEL_FILTER[channel]}"
        f"asetpts=PTS-STARTPTS-{warm + start * AAC_RATE - first}",
        "-c:a",
        "aac",
        "-ar",
        str(AAC_RATE),
        "-ac",
        "2",
        "-b:a",
        "160k",
        "-bsf:a",
        rf"noise=drop=lt(n\,{skip})+gte(n\,{stop})",
    ]


@lru_cache(maxsize=48)
def sound_segment(key, audio, start, copy, offset_ms=0, channel="auto"):
    if copy:
        # Trim the input keyframe preroll without re-encoding native AAC.
        offset = seek = str(start)
        codec = ["-ss", "0", "-t", str(SOUND_SECONDS), "-c:a", "copy"]
    else:
        position, codec = aac_window(start, SOUND_SECONDS, offset_ms, channel)
        seek = str(position)
        offset = str(start)
    with audio_workers:
        result = run(
            key[0],
            ["-ss", seek],
            [
                "-map",
                f"0:a:{audio}",
                *codec,
                "-output_ts_offset",
                offset,
                "-muxdelay",
                "0",
                "-f",
                "mpegts",
                "pipe:1",
            ],
        )
    if result.returncode or not result.stdout:
        if copy:
            return sound_segment(key, audio, start, False)
        raise HTTPException(422)
    return result.stdout


@app.get("/sound.ts")
def sound_chunk(
    path: str,
    audio: int = Query(ge=0),
    start: int = Query(ge=0, le=604800, multiple_of=SOUND_SECONDS),
    offset_ms: int = Query(0, ge=-2000, le=2000, multiple_of=10),
    channel: Channel = "auto",
):
    p = locate(path)
    streams = media_tracks(p)[0]
    if audio >= len(streams) or start >= duration(stamp(p)):
        raise HTTPException(404)
    return Response(
        sound_segment(
            stamp(p), audio, start,
            channel == "auto" and not offset_ms and streams[audio]["codec"] == "aac",
            offset_ms, channel,
        ),
        media_type="video/mp2t",
    )


@app.get("/play.m3u8")
def playlist(
    path: str, audio: int = Query(0, ge=0),
    offset_ms: int = Query(0, ge=-2000, le=2000, multiple_of=10),
    channel: Channel = "auto",
):
    validate_audio(locate(path), audio)
    seconds = duration(stamp(locate(path)))
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        "#EXT-X-TARGETDURATION:6",
        "#EXT-X-PLAYLIST-TYPE:VOD",
    ]
    for start in range(0, math.ceil(seconds), 6):
        lines.extend(
            [
                f"#EXTINF:{min(6, seconds - start):.3f},",
                "/chunk.ts?" + urlencode(dict(path=path, start=start, audio=audio))
                + (f"&offset_ms={offset_ms}" if offset_ms else "")
                + (f"&channel={channel}" if channel != "auto" else ""),
            ]
        )
    return Response(
        "\n".join(lines + ["#EXT-X-ENDLIST", ""]),
        media_type="application/vnd.apple.mpegurl",
    )


@app.get("/chunk.ts")
def chunk(
    path: str, start: int = Query(ge=0, le=604800), audio: int = Query(0, ge=0),
    offset_ms: int = Query(0, ge=-2000, le=2000, multiple_of=10),
    channel: Channel = "auto",
):
    validate_audio(locate(path), audio)
    p = locate(path)
    seek, codec = aac_window(start, 6, offset_ms, channel)
    trim = start - seek
    with encoder:
        result = run(
            p,
            ["-ss", str(seek)],
            [
                "-map",
                "0:v:0",
                "-map",
                f"0:a:{audio}" if audio else "0:a:0?",
                "-vf",
                f"trim=start={trim}:end={trim + 6},setpts=PTS-{trim}/TB,"
                "scale='min(1280,iw)':'min(720,ih)':force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1",
                "-c:v",
                "libx264",
                # Each HLS segment starts a fresh encoder. Keep video on the
                # TS clock instead of rounding its first PTS to a frame tick.
                "-fps_mode:v",
                "passthrough",
                "-enc_time_base:v",
                "1:90000",
                "-threads",
                "3",
                "-preset",
                "ultrafast",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "24",
                "-maxrate",
                "4M",
                "-bufsize",
                "6M",
                *codec,
                "-output_ts_offset",
                str(start),
                "-muxdelay",
                "0",
                "-f",
                "mpegts",
                "pipe:1",
            ],
        )
        if result.returncode or not result.stdout:
            raise HTTPException(422)
        return Response(result.stdout, media_type="video/mp2t")


app.mount("/", StaticFiles(directory="static", html=True))
