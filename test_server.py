import os, subprocess, tempfile, unittest
from pathlib import Path
from fastapi.testclient import TestClient


class Playback(unittest.TestCase):
    def test_browser(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "Clips"
            root.mkdir()
            video = root / "实验 & 运动.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "testsrc2=size=320x180:rate=24",
                    "-t",
                    "8",
                    "-c:v",
                    "libx264",
                    str(video),
                ],
                check=True,
            )
            video.with_suffix(".zh.srt").write_text(
                "1\n00:00:00,000 --> 00:00:02,000\n示例\n"
            )
            (root / "outside").symlink_to(Path(d))
            os.environ.update(MEDIA=str(root), STATE=d, ACCESS_CODE="fixture-only")
            from server import app

            c = TestClient(app, base_url="http://localhost")
            args = {"path": "Clips/" + video.name}
            self.assertEqual(c.get("/list").status_code, 401)
            c.headers.update({"x-stellar": "1"})
            self.assertEqual(
                c.post("/login", json={"code": "fixture-only"}).status_code, 204
            )
            for bad in ["Clips/..", "Clips/outside", "Clips/@eaDir", "/etc"]:
                self.assertEqual(c.get("/list", params={"path": bad}).status_code, 404)
            self.assertEqual(len(c.get("/list", params={"path": "Clips"}).json()), 1)
            self.assertEqual(len(c.get("/tracks", params=args).json()), 1)
            self.assertEqual(
                c.get("/stream", params=args, headers={"Range": "bytes=2-7"}).content,
                video.read_bytes()[2:8],
            )
            self.assertTrue(
                c.get("/thumb", params=args).content.startswith(b"\xff\xd8")
            )
            self.assertIn("#EXTINF:2.000", c.get("/play.m3u8", params=args).text)
            self.assertEqual(
                c.get("/chunk.ts", params={**args, "start": 6}).content[0], 71
            )
            self.assertEqual(c.get("/audio-info", params=args).json()["codecs"], [])
            from unittest.mock import patch

            with patch.dict(os.environ, OPENSUBTITLES_API_KEY="fixture-only"):
                with patch("subtitles.read") as call:
                    call.return_value = b'{"data":[{"attributes":{"language":"en","files":[{"file_id":1}]}}]}'
                    response = c.post(
                        "/captions/search", json=dict(query="Sky", year=2025, lang="en")
                    )
                    self.assertEqual(response.json()[0]["file_id"], 1)
                    self.assertIn("year=2025", call.call_args.args[0].full_url)
                    call.side_effect = [
                        b'{"link":"https://www.opensubtitles.com/download/example"}',
                        b"fixture",
                    ]
                    self.assertEqual(
                        c.post("/captions/download", json=dict(file_id=1)).json()[
                            "text"
                        ],
                        "fixture",
                    )
                    self.assertFalse(call.call_args.args[0].has_header("Api-key"))
                    call.side_effect = [b'{"link":"https://example.org"}']
                    self.assertEqual(
                        c.post("/captions/download", json=dict(file_id=1)).status_code,
                        502,
                    )
            for codec in ("ac3", "eac3", "aac"):
                clip = root / (codec + ".mkv")
                subprocess.run(
                    [
                        "ffmpeg",
                        "-loglevel",
                        "error",
                        "-i",
                        str(video),
                        "-f",
                        "lavfi",
                        "-i",
                        "sine=frequency=400",
                        "-c:v",
                        "copy",
                        "-c:a",
                        codec,
                        "-t",
                        "3",
                        str(clip),
                    ],
                    check=True,
                )
                path = {"path": "Clips/" + clip.name}
                self.assertEqual(
                    c.get("/audio-info", params=path).json()["codecs"], [codec]
                )
                chunk = c.get("/chunk.ts", params={**path, "start": 0})
                result = subprocess.run(
                    [
                        "ffmpeg",
                        "-loglevel",
                        "error",
                        "-i",
                        "pipe:0",
                        "-map",
                        "0:a:0",
                        "-f",
                        "s16le",
                        "pipe:1",
                    ],
                    input=chunk.content,
                    capture_output=True,
                    check=True,
                )
                self.assertTrue(any(result.stdout))
            c.post("/save", json={**args, "pos": 4, "duration": 8})
            c.post("/save", json={**args, "star": True})
            self.assertEqual(c.get("/list?mode=star").json()[0]["pos"], 4)

            # Use two tones so the test checks the selected audio, not only a URL.
            alt = root / "Field.mkv"
            english = root / "Field.en.srt"
            english.write_text("1\n00:00:00,000 --> 00:00:02,000\nMeadow\n")
            subprocess.run(
                [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-i",
                    str(video),
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=300",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=900",
                    "-i",
                    str(english),
                    "-i",
                    str(video.with_suffix(".zh.srt")),
                    "-map",
                    "0:v",
                    "-map",
                    "1:a",
                    "-map",
                    "2:a",
                    "-map",
                    "3:s",
                    "-map",
                    "4:s",
                    "-metadata:s:a:1",
                    "language=chi",
                    "-t",
                    "5",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    "-c:s",
                    "srt",
                    str(alt),
                ],
                check=True,
            )
            params = {"path": "Clips/Field.mkv"}
            info = c.get("/audio-info", params=params).json()
            self.assertEqual(info["audio"][1]["lang"], "chi")
            self.assertEqual(len(info["embedded"]), 2)
            self.assertEqual(len(info["external"]), 1)
            for i, caption in enumerate(["Meadow", "示例"]):
                self.assertIn(
                    caption, c.get("/embedded", params={**params, "index": i}).text
                )
            self.assertEqual(
                c.get("/embedded", params={**params, "index": 2}).status_code, 404
            )
            for i, freq in enumerate((300, 900)):
                from array import array

                for manifest_path, segment_path in [
                    ("/play.m3u8", "/chunk.ts"),
                    ("/sound.m3u8", "/sound.ts"),
                ]:
                    manifest = c.get(manifest_path, params={**params, "audio": i}).text
                    part = next(
                        line
                        for line in manifest.splitlines()
                        if line.startswith(segment_path)
                    )
                    audio = c.get(part).content
                    if segment_path == "/sound.ts":
                        streams = subprocess.run(
                            [
                                "ffprobe",
                                "-loglevel",
                                "error",
                                "-show_entries",
                                "stream=codec_type",
                                "-of",
                                "csv",
                                "pipe:0",
                            ],
                            input=audio,
                            capture_output=True,
                            check=True,
                        ).stdout
                        self.assertIn(b"audio", streams)
                        self.assertNotIn(b"video", streams)
                    samples = subprocess.run(
                        [
                            "ffmpeg",
                            "-loglevel",
                            "error",
                            "-i",
                            "pipe:0",
                            "-vn",
                            "-ar",
                            "8000",
                            "-ac",
                            "1",
                            "-f",
                            "s16le",
                            "pipe:1",
                        ],
                        input=audio,
                        capture_output=True,
                        check=True,
                    ).stdout
                    wave = array("h", samples)[8000:16000]
                    self.assertAlmostEqual(
                        sum(a <= 0 < b for a, b in zip(wave, wave[1:])), freq, delta=4
                    )
            self.assertEqual(
                c.get(
                    "/sound.ts", params={**params, "audio": 2, "start": 0}
                ).status_code,
                404,
            )
            self.assertEqual(
                c.get(
                    "/sound.ts", params={**params, "audio": 0, "start": 12}
                ).status_code,
                404,
            )
            self.assertEqual(
                c.get(
                    "/chunk.ts", params={**params, "audio": 3, "start": 0}
                ).status_code,
                404,
            )
            pref = dict(audio=1, main="s:0", second="s:1", delay=-0.2, font=24)
            self.assertEqual(
                c.post("/choice", json={**params, **pref}).status_code, 200
            )
            self.assertEqual(c.get("/audio-info", params=params).json()["choice"], pref)
            # A long black opening should not become the permanent cover.
            fade = root / "Sunrise.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-loglevel",
                    "error",
                    "-i",
                    str(video),
                    "-vf",
                    "drawbox=color=black:t=fill:enable='lt(t,3)'",
                    str(fade),
                ],
                check=True,
            )
            source = {"path": "Clips/Sunrise.mp4"}
            black = c.get("/thumb", params={**source, "t": 0}).content
            cover = c.get("/thumb", params=source).content
            self.assertGreater(len(cover), len(black) * 2)
            self.assertEqual(cover, c.get("/thumb", params=source).content)
            self.assertEqual(black, c.get("/thumb", params={**source, "t": 1}).content)
            self.assertGreater(
                len(c.get("/thumb", params={**source, "preview": 7}).content),
                len(black) * 2,
            )
            self.assertEqual(
                c.get("/thumb", params={**source, "preview": 10}).status_code, 422
            )

            # Last shown frame can move backwards and survives completion.
            for ms, pos in [(4500, 4.52), (1000, 1.02), (7958, 0)]:
                c.post(
                    "/save", json={**source, "duration": 8, "pos": pos, "frame_ms": ms}
                )
                c.post("/save", json={**source, "star": True})
                entry = c.get("/list?mode=recent").json()[0]
                self.assertEqual((entry["frame_ms"], entry["pos"]), (ms, pos))
                still = c.get("/thumb", params={**source, "frame_ms": ms})
                self.assertEqual(still.status_code, 200)
                self.assertEqual(still.content == black, ms == 1000)
            self.assertEqual(c.get("/thumb", params=source).content, cover)
