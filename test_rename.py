"""Run in a fresh interpreter, using only files in a new temporary directory."""

import os, sys, tempfile, unittest
from pathlib import Path
from unittest.mock import patch
from fastapi import HTTPException


class RenameTests(unittest.TestCase):
    def test_operations(self):
        with tempfile.TemporaryDirectory(dir=os.environ.get("TEST_BASE")) as tmp:
            folder = Path(tmp).resolve() / "Clips"
            folder.mkdir()
            with patch.dict(
                os.environ, MEDIA=str(folder), STATE=tmp, ALLOW_RENAME="1", ACCESS_CODE="fixture-only"
            ):
                import importlib.util

                spec = importlib.util.spec_from_file_location(
                    "sandbox_server", Path(__file__).with_name("server.py")
                )
                app = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(app)
            import renames as r

            routes = {
                a.path: a.endpoint for a in app.app.routes if hasattr(a, "endpoint")
            }
            old = "Clips/Shore.MKV"
            new = "Clips/小岛 (2025).MKV"
            video = folder / "Shore.MKV"
            video.write_bytes(b"synthetic")
            sub = folder / "Shore.zh.srt"
            sub.write_bytes(b"captions")
            (folder / "Shore.part.MKV").write_bytes(b"other")
            (folder / "Shore.part.srt").write_bytes(b"other captions")
            app.save(app.Update(path=old, pos=6, duration=12, frame_ms=5900))
            app.save(app.Update(path=old, star=True))
            app.choice(
                app.Choice(
                    path=old,
                    audio=0,
                    main="e:Clips/Shore.zh.srt",
                    second="",
                    font=24,
                    delay=1,
                )
            )

            import subtitles

            sample = subtitles.Shared(
                path=old, name="Cloud.srt", text="1\n00:00:00,000 --> 00:00:03,000\n云"
            )
            shared = routes["/captions/save"](sample)
            self.assertEqual(shared, routes["/captions/save"](sample))
            with self.assertRaises(HTTPException):
                routes["/captions/save"](sample.model_copy(update={"text": "invalid"}))
            with self.assertRaises(HTTPException):
                routes["/captions/text"]("Clips/Shore.part.MKV", shared["id"])

            def request(stem="小岛 (2025)", preview="", path=old):
                return routes["/rename"](
                    r.Rename(path=path, stem=stem, preview=preview)
                )

            for bad in (
                "../other",
                "/root",
                "..",
                "a\\b",
                "Shore.part",
                "@files",
                "#recycle",
                "a" * 252,
            ):
                with self.assertRaises(HTTPException):
                    request(bad)
            for path in (
                "Clips/../Shore.MKV",
                "Clips/Shore.zh.srt",
                "NotClips/Shore.MKV",
            ):
                with self.assertRaises(HTTPException):
                    request(path=path)
            link = folder / "link.MKV"
            link.symlink_to(video)
            with self.assertRaises(HTTPException):
                request(path="Clips/link.MKV")
            lock = r.Lease(path=old, session="testsession")
            with patch.object(r.time, "monotonic", return_value=100) as clock:
                ident = routes["/playing"](lock)["movie_id"]
                with patch.object(Path, "stat", side_effect=AssertionError("file lookup")), patch.object(
                    app.sqlite3, "connect", side_effect=AssertionError("database lookup")
                ):
                    for n in range(1, 181):
                        clock.return_value = 100 + 20 * n
                        self.assertEqual(routes["/playing"](lock)["movie_id"], ident)
                clock.return_value += 66
                with patch.object(Path, "stat", side_effect=AssertionError("revalidate")):
                    with self.assertRaisesRegex(AssertionError, "revalidate"):
                        routes["/playing"](lock)
            self.assertEqual(routes["/playing"](lock)["movie_id"], ident)
            self.assertEqual(routes["/watch"](ident)["path"], old)
            with self.assertRaises(HTTPException):
                request()
            lock.release = True
            routes["/playing"](lock)
            plan = request()
            self.assertEqual(len(plan["files"]), 2)
            self.assertTrue(video.exists())
            sub.write_bytes(b"changed caption")
            with self.assertRaises(HTTPException):
                request(preview=plan["preview"])
            plan = request()
            target = folder / "小岛 (2025).zh.srt"
            target.write_bytes(b"reserved")
            with self.assertRaises(HTTPException):
                request(preview=plan["preview"])
            self.assertEqual(target.read_bytes(), b"reserved")
            target.unlink()
            original = r.move

            def interrupt(fd, src, dst):
                if src == sub.name:
                    raise PermissionError()
                original(fd, src, dst)

            with patch.object(r, "move", interrupt):
                with self.assertRaises(HTTPException):
                    request(preview=plan["preview"])
            self.assertTrue(video.exists() and sub.exists())
            done = request(preview=plan["preview"])
            self.assertEqual(done["path"], new)
            self.assertEqual(
                routes["/captions/text"](new, shared["id"]).body.decode(), sample.text
            )
            self.assertEqual(routes["/watch"](ident)["path"], new)
            self.assertTrue(target.exists())
            self.assertTrue((folder / "Shore.part.srt").exists())
            row = app.listing(mode="star")[0]
            self.assertEqual((row["path"], row["pos"], row["frame_ms"]), (new, 6, 5900))
            with app.db() as c:
                self.assertEqual(
                    c.execute(
                        "SELECT main FROM choices WHERE path=?", (new,)
                    ).fetchone()[0],
                    "e:Clips/小岛 (2025).zh.srt",
                )
            token = r.Undo(token=done["undo"])
            video.write_bytes(b"occupied")
            with self.assertRaises(HTTPException):
                routes["/undo"](token)
            self.assertEqual(video.read_bytes(), b"occupied")
            video.unlink()
            routes["/undo"](token)
            self.assertEqual(
                routes["/captions/text"](old, shared["id"]).body.decode(), sample.text
            )
            self.assertEqual(video.read_bytes(), b"synthetic")
            self.assertEqual(routes["/watch"](ident)["path"], old)
            self.assertEqual(sub.read_bytes(), b"changed caption")
            self.assertEqual(app.listing(mode="recent")[0]["path"], old)
            with self.assertRaises(HTTPException):
                routes["/undo"](token)
            # A newly created target between preview and the kernel call must survive.
            with r.directory(app.roots, old) as fd:
                with self.assertRaises(FileExistsError):
                    r.move(fd, video.name, sub.name)
            self.assertEqual(sub.read_bytes(), b"changed caption")

            video.write_bytes(b"another video")
            with self.assertRaises(HTTPException):
                routes["/watch"](ident)


if __name__ == "__main__":
    unittest.main()
