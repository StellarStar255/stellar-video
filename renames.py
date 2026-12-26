"""Single-directory video renames, with a durable rollback plan."""

import ctypes
import hashlib
import json
import os
import re
import stat
import sys
import threading
import time
import unicodedata
import uuid
from contextlib import contextmanager
from pathlib import Path

from fastapi import HTTPException
from pydantic import BaseModel, Field

lock = threading.RLock()


def conflict(reason):
    raise HTTPException(409, reason)


def normalized(s):
    return unicodedata.normalize("NFC", s).casefold()


def move(fd, src, dst):
    # The existence check in the dialog is advisory. Enforce exclusivity in the kernel.
    libc = ctypes.CDLL(None, use_errno=True)
    fn, flag = ("renameatx_np", 4) if sys.platform == "darwin" else ("renameat2", 1)
    call = getattr(libc, fn, None)
    if not call:
        conflict("当前系统不支持安全改名")
    if call(fd, os.fsencode(src), fd, os.fsencode(dst), flag) != 0:
        err = ctypes.get_errno()
        raise OSError(err, os.strerror(err))


@contextmanager
def directory(roots, path):
    bits = path.split("/")
    if (
        bits[0] not in roots
        or len(bits) < 2
        or any(
            not x or x.startswith((".", "@", "#recycle", "#snapshot")) or "\0" in x
            for x in bits
        )
    ):
        raise HTTPException(404, "文件不可用")
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    fd = os.open(roots[bits[0]], flags)
    try:
        for name in bits[1:-1]:
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def identity(fd, name):
    try:
        s = os.stat(name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(s.st_mode):
        conflict("文件类型已变更或存在同名目录")
    return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns]


def rollback(fd, changes):
    for src, dst, token in reversed(changes):
        if identity(fd, src) == token:
            continue
        if identity(fd, dst) != token:
            conflict("文件已变更，请检查目录后再操作")
        move(fd, dst, src)


class Rename(BaseModel):
    path: str
    stem: str = Field(max_length=255)
    preview: str = ""


class Undo(BaseModel):
    token: str


class Lease(BaseModel):
    path: str
    session: str = Field(min_length=8, max_length=80)
    release: bool = False


def attach(app, roots, db, locate, videos, subs, enabled):
    with db() as c:
        c.execute(
            "CREATE TABLE IF NOT EXISTS rename_log(id TEXT PRIMARY KEY,old TEXT,new TEXT,changes TEXT,undo TEXT,pending INTEGER)"
        )
        c.execute(
            "CREATE TABLE IF NOT EXISTS local_keys(path TEXT PRIMARY KEY,origin TEXT)"
        )

        c.execute(
            "CREATE TABLE IF NOT EXISTS movie_links(path TEXT PRIMARY KEY, movie_id TEXT UNIQUE, fingerprint TEXT)"
        )

    def fingerprint(path):
        s = locate(path).stat()
        return f"{s.st_ino}:{s.st_size}:{s.st_mtime_ns}"

    def movie_id(path):
        signature = fingerprint(path)
        with db() as c:
            row = c.execute(
                "SELECT movie_id FROM movie_links WHERE path=? AND fingerprint=?",
                (path, signature),
            ).fetchone()
            if row:
                return row[0]
            ident = uuid.uuid4().hex
            c.execute(
                "INSERT OR REPLACE INTO movie_links VALUES(?,?,?)",
                (path, ident, signature),
            )
            return ident

    @app.get("/watch")
    def resolve(movie_id: str):
        with lock, db() as c:
            row = c.execute(
                "SELECT path,fingerprint FROM movie_links WHERE movie_id=?", (movie_id,)
            ).fetchone()
            if not row or fingerprint(row["path"]) != row["fingerprint"]:
                raise HTTPException(404, "影片链接已失效")
            return {"path": row["path"]}

    def recover():
        with db() as c:
            for row in c.execute("SELECT * FROM rename_log WHERE pending=1").fetchall():
                with directory(roots, row["old"]) as fd:
                    rollback(fd, json.loads(row["changes"]))
                c.execute("DELETE FROM rename_log WHERE id=?", (row["id"],))

    if enabled:
        try:
            recover()
        except (HTTPException, OSError):
            pass  # Leave journal intact; refuse further writes until reconciled.

    @app.get("/capabilities")
    def capabilities():
        return {"rename": enabled}

    # Each live session retains its share ID so a paused player can renew
    # the rename guard without opening SQLite or statting the video.
    leases = {}

    @app.post("/playing")
    def playing(item: Lease):
        with lock:
            now = time.monotonic()
            for k in [k for k, (until, _) in leases.items() if until <= now]:
                del leases[k]
            key = (item.path, item.session)
            if item.release:
                leases.pop(key, None)
            else:
                ident = leases[key][1] if key in leases else movie_id(item.path)
                leases[key] = (now + 65, ident)
                return {"movie_id": ident}
        return True

    def check(fd, path, new, changes):
        if any(
            p == path and until > time.monotonic() for (p, _), (until, _) in leases.items()
        ):
            conflict("视频正在播放，请先退出播放器再改名")
        occupied = {normalized(x): x for x in os.listdir(fd)}
        targets = set()
        for src, dst, token in changes:
            if not token or identity(fd, src) != token:
                conflict("文件已变化，请刷新后重试")
            if len(os.fsencode(dst)) > 255:
                conflict("文件名过长，请缩短名称")
            key = normalized(dst)
            if key in targets or (key in occupied and occupied[key] != src):
                conflict("已有同名文件，未覆盖：" + dst)
            targets.add(key)
        with db() as c:
            for table in ("library", "choices", "captions", "local_keys"):
                if c.execute(f"SELECT 1 FROM {table} WHERE path=?", (new,)).fetchone():
                    conflict("新名称已有观看记录，请换一个名称")

    def plan(fd, item):
        stem = item.stem.strip()
        if (
            not stem
            or stem.startswith((".", "@", "#"))
            or stem.endswith(".")
            or re.search(r'[\\/:*?"<>|\x00-\x1f\x7f]', stem)
        ):
            conflict("名称不能为空，不能以点、@、# 开头，也不能包含路径或特殊字符")
        src = Path(item.path)
        if src.suffix.lower() not in videos:
            conflict("仅可修改视频文件名")
        dest = stem + src.suffix
        if src.name == dest:
            conflict("请输入不同的名称")
        names = os.listdir(fd)
        if src.name not in names:
            conflict("视频已移动，请刷新列表")
        changes = [[src.name, dest, identity(fd, src.name)]]
        others = [
            normalized(Path(n).stem)
            for n in names
            if Path(n).suffix.lower() in videos and n != src.name
        ]
        old = normalized(src.stem)
        if normalized(stem) in others:
            conflict("存在同名视频，可能导致字幕混用")
        for name in sorted(names):
            if Path(name).suffix.lower() not in subs or name.startswith("."):
                continue
            key = normalized(name)
            if not key.startswith(old + "."):
                if key.startswith(normalized(stem) + "."):
                    conflict("新名称已有关联字幕：" + name)
                continue
            if any(len(x) > len(old) and key.startswith(x + ".") for x in others):
                continue
            if old in others:
                conflict("多个视频共用同名字幕，无法确定归属")
            suffix = name.split(".", src.stem.count(".") + 1)[-1]
            new_sub = stem + "." + suffix
            if any(
                normalized(new_sub).startswith(x + ".")
                and len(x) > len(normalized(stem))
                for x in others
            ):
                conflict("目标字幕会与其他视频关联，请换一个名称")
            changes.append([name, new_sub, identity(fd, name)])
        return str(src.with_name(dest)), changes

    def commit(fd, old, new, changes, undo=""):
        token = uuid.uuid4().hex
        with db() as c:
            c.execute(
                "INSERT INTO rename_log VALUES(?,?,?,?,?,1)",
                (token, old, new, json.dumps(changes), undo),
            )
        try:
            with db() as c:
                c.execute("BEGIN IMMEDIATE")
                for src, dst, fingerprint in changes:
                    if identity(fd, src) != fingerprint:
                        conflict("文件已变化，请重试")
                    move(fd, src, dst)
                for src, dst, _ in changes[1:]:
                    before, after = (
                        "e:" + str(Path(old).with_name(x)) for x in (src, dst)
                    )
                    for col in ("main", "second"):
                        c.execute(
                            f"UPDATE choices SET {col}=? WHERE path=? AND {col}=?",
                            (after, old, before),
                        )
                c.execute("INSERT OR IGNORE INTO local_keys VALUES(?,?)", (old, old))
                # A removed file may have left a stale link at the destination.
                c.execute("DELETE FROM movie_links WHERE path=?", (new,))
                for table in (
                    "choices",
                    "library",
                    "captions",
                    "local_keys",
                    "movie_links",
                ):
                    c.execute(f"UPDATE {table} SET path=? WHERE path=?", (new, old))
                if undo:
                    c.execute("DELETE FROM rename_log WHERE id IN (?,?)", (undo, token))
                else:
                    c.execute("UPDATE rename_log SET pending=0 WHERE id=?", (token,))
                    c.execute(
                        "DELETE FROM rename_log WHERE rowid NOT IN (SELECT rowid FROM rename_log ORDER BY rowid DESC LIMIT 100)"
                    )
        except Exception:
            try:
                rollback(fd, changes)
                with db() as c:
                    c.execute("DELETE FROM rename_log WHERE id=?", (token,))
            except Exception:
                conflict("未能完整恢复原名，请检查目录。恢复记录已保留")
            raise
        return dict(
            path=new, old=old, name=Path(new).name, undo=token if not undo else ""
        )

    @contextmanager
    def guard():
        if not enabled:
            raise HTTPException(403, "当前视频库只读")
        with lock:
            try:
                recover()
                yield
            except FileExistsError:
                conflict("目标已存在，未覆盖")
            except PermissionError:
                conflict("没有修改此目录的权限")
            except OSError:
                conflict("目录不可写或文件已变化，未完成改名")

    @app.post("/rename")
    def rename(item: Rename):
        if len(item.path.encode()) > 4096:
            conflict("路径过长")
        with guard(), directory(roots, item.path) as fd:
            new, changes = plan(fd, item)
            check(fd, item.path, new, changes)
            digest = hashlib.sha256(
                json.dumps([item.path, changes]).encode()
            ).hexdigest()
            if not item.preview:
                return dict(preview=digest, files=[pair[:2] for pair in changes])
            if item.preview != digest:
                conflict("预览后文件发生变化，请重新打开改名面板")
            return commit(fd, item.path, new, changes)

    @app.post("/undo")
    def undo(item: Undo):
        with guard(), db() as c:
            row = c.execute(
                "SELECT * FROM rename_log WHERE id=? AND pending=0", (item.token,)
            ).fetchone()
            if not row:
                conflict("此操作已撤销或已过期")
            old, new = row["new"], row["old"]
            changes = [[b, a, t] for a, b, t in json.loads(row["changes"])]
            with directory(roots, old) as fd:
                check(fd, old, new, changes)
                return commit(fd, old, new, changes, item.token)
