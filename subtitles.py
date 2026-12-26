import hashlib, json, os, re
from urllib.request import Request, HTTPRedirectHandler, build_opener
from urllib.error import HTTPError
from urllib.parse import urlencode, urlsplit
from fastapi import HTTPException, Response
from pydantic import BaseModel, Field

LIMIT = 5_000_000


class Shared(BaseModel):
    path: str
    name: str = Field(min_length=1, max_length=300)
    text: str = Field(min_length=1, max_length=LIMIT)


class Search(BaseModel):
    query: str = Field(min_length=1, max_length=160)
    lang: str = Field(pattern=r"^(zh-cn|zh-tw|en|zh-cn,zh-tw,en)$")
    year: int | None = Field(default=None, ge=1880, le=2100)
    season_number: int | None = Field(default=None, ge=0, le=999)
    episode_number: int | None = Field(default=None, ge=1, le=9999)


class Download(BaseModel):
    file_id: int = Field(gt=0, lt=2**40)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def read(request):
    try:
        with build_opener(NoRedirect).open(request, timeout=12) as response:
            raw = response.read(LIMIT + 1)
            if len(raw) > LIMIT:
                raise HTTPException(413, "字幕数据超过 5 MB")
            return raw
    except HTTPError as e:
        if e.code in (406, 429):
            raise HTTPException(429, "字幕服务额度已用完或请求过快，请稍后再试")
        if e.code in (401, 403):
            raise HTTPException(502, "字幕服务拒绝访问，请检查密钥或改用网页搜索")
    except (OSError, ValueError):
        pass
    raise HTTPException(502, "无法连接字幕服务，请稍后重试或使用网页搜索")


def service(key, route, payload=None):
    if not key:
        raise HTTPException(503, "NAS 尚未配置 OpenSubtitles 密钥")
    req = Request(
        "https://api.opensubtitles.com/api/v1/" + route,
        data=json.dumps(payload).encode() if payload else None,
        headers={
            "Api-Key": key,
            "User-Agent": "StellarVideo v1.0",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    try:
        return json.loads(read(req))
    except ValueError:
        raise HTTPException(502, "字幕服务返回异常")


def download(link):
    u = urlsplit(link)
    if u.scheme != "https" or not re.fullmatch(
        r"(?:[a-zA-Z0-9-]+\.)*opensubtitles\.(com|org)", u.netloc
    ):
        raise HTTPException(502, "字幕下载地址无效")
    return read(Request(link, headers={"User-Agent": "StellarVideo v1.0"})).decode(
        "utf-8-sig", errors="replace"
    )


def results(data):
    found = []
    for row in data.get("data", []):
        a = row["attributes"]
        feature = a.get("feature_details") or {}
        for f in a.get("files", []):
            label = str(
                a.get("release")
                or f.get("file_name")
                or feature.get("title")
                or f["file_id"]
            )[:180]
            found.append(
                dict(
                    file_id=f["file_id"],
                    label=label,
                    lang=a.get("language"),
                    year=feature.get("year"),
                    downloads=a.get("download_count") or 0,
                    auto=bool(a.get("machine_translated") or a.get("ai_translated")),
                )
            )
    return found[:60]


def attach(app, data, db, locate, lock):
    with db() as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS captions(path TEXT,id TEXT,name TEXT,text TEXT,PRIMARY KEY(path,id))"
        )

    def key():
        file = data / "opensubtitles.key"
        return os.getenv("OPENSUBTITLES_API_KEY", "").strip() or (
            file.read_text().strip() if file.is_file() else ""
        )

    @app.post("/captions/save")
    def save(item: Shared):
        raw = item.text.encode()
        if len(raw) > LIMIT:
            raise HTTPException(413, "字幕超过 5 MB")
        if (
            not re.search(
                r"(?m)^(?:Dialogue:|[ \t]*\d{1,3}:\d\d[\d:.,]*[ \t]*-->)",
                item.text.replace("\r", "\n"),
            )
            or "\0" in item.text
        ):
            raise HTTPException(422, "无法解析字幕")
        name = item.name.strip()
        if not name or re.search(r"[/\\\x00-\x1f]", name):
            raise HTTPException(422, "字幕名无效")
        ident = "n:" + hashlib.sha256(raw).hexdigest()
        with lock, db() as c:
            locate(item.path)
            row = c.execute(
                "SELECT name FROM captions WHERE path=? AND id=?", (item.path, ident)
            ).fetchone()
            if row:
                return dict(id=ident, name=row[0])
            if (
                c.execute(
                    "SELECT count(*) FROM captions WHERE path=?", (item.path,)
                ).fetchone()[0]
                >= 20
            ):
                raise HTTPException(409, "每部影片最多保存 20 份字幕")
            c.execute(
                "INSERT INTO captions VALUES(?,?,?,?)",
                (item.path, ident, name, item.text),
            )
        return dict(id=ident, name=name)

    @app.get("/captions/text")
    def caption(path: str, id: str):
        locate(path)
        with db() as c:
            row = c.execute(
                "SELECT text FROM captions WHERE path=? AND id=?", (path, id)
            ).fetchone()
        if not row:
            raise HTTPException(404)
        return Response(row[0], media_type="text/plain")

    @app.post("/captions/search")
    def search(item: Search):
        params = item.model_dump(exclude_none=True)
        params["languages"] = params.pop("lang")
        return results(service(key(), "subtitles?" + urlencode(params)))

    @app.post("/captions/download")
    def fetch(item: Download):
        info = service(key(), "download", dict(file_id=item.file_id, sub_format="srt"))
        return dict(text=download(info.get("link", "")))

    return lambda: bool(key())
