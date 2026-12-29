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

            # Left and right carry different tones. Verify decoded channels,
            # including switching back to unmodified AAC with a warm cache.
            import math

            split = root / "Duet.mp4"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-i",
                    str(video),
                    "-f",
                    "lavfi",
                    "-i",
                    "aevalsrc=0.25*sin(2*PI*400*t)|0.25*sin(2*PI*800*t):d=3:s=48000",
                    "-map",
                    "0:v",
                    "-map",
                    "1:a",
                    "-t",
                    "3",
                    "-c:v",
                    "copy",
                    "-c:a",
                    "aac",
                    str(split),
                ],
                check=True,
            )
            duet = dict(path="Clips/Duet.mp4", audio=0)
            self.assertEqual(info["audio"][0]["layout"], "1.0")
            self.assertEqual(
                c.get("/audio-info", params=duet).json()["audio"][0]["layout"], "2.0"
            )

            def strengths(samples):
                def energy(hz):
                    return abs(
                        sum(
                            v * math.sin(2 * math.pi * i * hz / 8000)
                            for i, v in enumerate(samples)
                        )
                    ) + abs(
                        sum(
                            v * math.cos(2 * math.pi * i * hz / 8000)
                            for i, v in enumerate(samples)
                        )
                    )

                return tuple(energy(hz) > 500000 for hz in (400, 800))

            left, right, both = (True, False), (False, True), (True, True)
            for endpoint in ("/sound.m3u8", "/play.m3u8"):
                for mode, expected in [
                    ("left", (left, left)),
                    ("right", (right, right)),
                    ("mono", (both, both)),
                    ("stereo", (left, right)),
                    ("auto", (left, right)),
                ]:
                    with self.subTest(endpoint=endpoint, mode=mode):
                        options = dict(
                            duet, channel=mode, offset_ms=180 if mode == "mono" else 0
                        )
                        manifest = c.get(endpoint, params=options).text
                        uri = next(
                            x for x in manifest.splitlines() if x.startswith("/")
                        )
                        blob = c.get(uri).content
                        samples = array(
                            "h",
                            subprocess.check_output(
                                [
                                    "ffmpeg",
                                    "-v",
                                    "error",
                                    "-i",
                                    "pipe:0",
                                    "-map",
                                    "0:a:0",
                                    "-ar",
                                    "8000",
                                    "-f",
                                    "s16le",
                                    "pipe:1",
                                ],
                                input=blob,
                            ),
                        )
                        self.assertEqual(
                            tuple(
                                strengths(samples[16000 + i : 24000 : 2])
                                for i in range(2)
                            ),
                            expected,
                        )
                self.assertEqual(
                    c.get(endpoint, params=dict(duet, channel="unknown")).status_code,
                    422,
                )

            def decode(data):
                return array(
                    "h",
                    subprocess.check_output(
                        [
                            "ffmpeg",
                            "-v",
                            "quiet",
                            "-f",
                            "mpegts",
                            "-i",
                            "pipe:0",
                            "-map",
                            "0:a:0",
                            "-ar",
                            "8000",
                            "-ac",
                            "1",
                            "-f",
                            "s16le",
                            "pipe:1",
                        ],
                        input=data,
                    ),
                )

            # Audio-only HLS joins whole AAC packets. Measure decoded content
            # as well as clocks so encoder padding cannot accumulate unnoticed.
            for filename in ("Timing.mp4", "Timing.mkv"):
                pulse = root / filename
                subprocess.run(
                    [
                        "ffmpeg",
                        "-v",
                        "error",
                        "-f",
                        "lavfi",
                        "-i",
                        "color=s=160x90:r=10:d=74",
                        "-f",
                        "lavfi",
                        "-i",
                        "aevalsrc='if(lt(mod(t,1),0.08),0.4*sin(2*PI*880*t),0)':s=48000:d=74",
                        "-map",
                        "0:v",
                        "-map",
                        "1:a",
                        "-map",
                        "1:a",
                        "-map",
                        "1:a",
                        "-c:v",
                        "libx264",
                        "-preset",
                        "ultrafast",
                        "-g",
                        "40",
                        "-c:a:0",
                        "ac3",
                        "-c:a:1",
                        "aac",
                        "-c:a:2",
                        "libmp3lame",
                        "-ar:a:2",
                        "44100",
                        str(pulse),
                    ],
                    check=True,
                )
                for track in (0, 1, 2):

                    def part(t):
                        response = c.get(
                            "/sound.ts",
                            params=dict(path="Clips/" + filename, audio=track, start=t),
                        )
                        self.assertEqual(response.status_code, 200)
                        return response.content

                    pcm = decode(b"".join(part(t) for t in range(0, 72, 12)))
                    self.assertLessEqual(abs(len(pcm) - 72 * 8000), 180)
                    marks = []
                    for i, x in enumerate(pcm):
                        if abs(x) > 3500 and (not marks or i - marks[-1] > 4000):
                            marks.append(i)
                    self.assertEqual(len(marks), 72)
                    # At file start, the decoder may need one 32 ms AC3 frame.
                    self.assertLess(marks[0], 320)
                    self.assertLess(
                        max(abs(i - t * 8000) for t, i in enumerate(marks) if t), 240
                    )
                    self.assertAlmostEqual(len(decode(part(72))) / 8000, 2, delta=0.05)

            # Decode pulses through the same HLS URLs as the Apple player.
            params = dict(path="Clips/Timing.mp4", audio=1)
            for offset in (0, -2000, -180, -10, 10, 180, 2000):
                with self.subTest(offset=offset):
                    manifest = c.get(
                        "/play.m3u8", params={**params, "offset_ms": offset}
                    ).text
                    urls = [line for line in manifest.splitlines() if line.startswith("/chunk.ts")]
                    self.assertTrue(urls and (not offset or all(f"offset_ms={offset}" in url for url in urls)))
                    pcm = decode(b"".join(c.get(url).content for url in urls[:3]))
                    self.assertAlmostEqual(len(pcm) / 8000, 18, delta=0.03)
                    marks = []
                    for i, x in enumerate(pcm):
                        if abs(x) > 1000 and (not marks or i - marks[-1] > 4000):
                            marks.append(i)
                    # Ignore the initial AAC transient and the partial tail.
                    # Include both segment joins and the two-second limits.
                    middle = [m for m in marks if 4000 < m < 140000]
                    expected = [
                        i * 8000 + offset * 8 for i in range(20)
                        if 4000 < i * 8000 + offset * 8 < 140000
                    ]
                    self.assertEqual(len(middle), len(expected))
                    for actual, wanted in zip(middle, expected):
                        # Encoder priming affects the very first source pulse.
                        tolerance = 160 if wanted == offset * 8 else 24
                        self.assertAlmostEqual(actual, wanted, delta=tolerance)
            # Direct web playback uses a separate audio-only playlist.
            # Check the 12-second join with opposite offsets on the same AAC track.
            for offset in (180, -180, 10, -10):
                manifest = c.get("/sound.m3u8", params={**params, "offset_ms": offset}).text
                urls = [line for line in manifest.splitlines() if line.startswith("/sound.ts")]
                self.assertTrue(urls and all(f"offset_ms={offset}" in url for url in urls))
                pcm = decode(b"".join(c.get(url).content for url in urls[:2]))
                marks = []
                for i, x in enumerate(pcm):
                    if abs(x) > 1000 and (not marks or i - marks[-1] > 4000):
                        marks.append(i)
                middle = [m for m in marks if 4000 < m < 188000]
                self.assertEqual(len(middle), 23)
                for sec, mark in enumerate(middle, 1):
                    self.assertAlmostEqual(mark, sec * 8000 + offset * 8, delta=24)
            for invalid in (-2010, 2001, 15):
                self.assertEqual(c.get("/sound.m3u8", params={**params, "offset_ms": invalid}).status_code, 422)
                self.assertEqual(c.get("/play.m3u8", params={**params, "offset_ms": invalid}).status_code, 422)

            # Silence between the pulses above can hide a dropout. Decode a
            # continuous tone across both kinds of HLS joins, including the
            # fractional AAC frame boundary at 12 seconds in an MKV.
            tone = root / "Signal.mkv"
            subprocess.run(
                [
                    "ffmpeg",
                    "-v",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=s=160x90:r=24000/1001:d=26",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=frequency=1000:sample_rate=48000:duration=26",
                    "-map",
                    "0:v",
                    "-map",
                    "1:a",
                    "-map",
                    "1:a",
                    "-c:v",
                    "libx264",
                    "-g",
                    "170",
                    "-c:a:0",
                    "ac3",
                    "-c:a:1",
                    "eac3",
                    str(tone),
                ],
                check=True,
            )
            for route, step in (("/sound.ts", 12), ("/chunk.ts", 6)):
                for track in (0, 1):
                    with self.subTest(route=route, track=track):
                        parts = []
                        for start in range(0, 26, step):
                            response = c.get(
                                route,
                                params=dict(
                                    path="Clips/Signal.mkv", audio=track, start=start
                                ),
                            )
                            self.assertEqual(response.status_code, 200)
                            parts.append(response.content)
                        # Fractional frame rates do not land on six-second
                        # boundaries. Preserve each frame's time on the global
                        # audio timeline, including after a rendition switch.
                        if route == "/chunk.ts":
                            def frame_times(blob):
                                output = subprocess.check_output(
                                    [
                                        "ffprobe", "-v", "error", "-select_streams", "v:0",
                                        "-show_entries", "frame=best_effort_timestamp_time",
                                        "-of", "csv=p=0", "pipe:0",
                                    ],
                                    input=blob,
                                )
                                return [
                                    float(line.split(b",")[0])
                                    for line in output.splitlines() if line[:1].isdigit()
                                ]

                            original = frame_times(tone.read_bytes())
                            actual = [pts for part in parts for pts in frame_times(part)]
                            self.assertEqual(len(original), len(actual))
                            for expected, observed in zip(original, actual):
                                self.assertAlmostEqual(observed, expected, delta=0.001)
                        samples = decode(b"".join(parts))
                        self.assertAlmostEqual(len(samples) / 8000, 26, delta=0.05)

                        # Compare each millisecond with steady-state energy.
                        def energy(i):
                            return sum(x * x for x in samples[i : i + 8])

                        reference = energy(8000)
                        self.assertGreater(reference, 0)
                        for join in range(step, 26, step):
                            center = join * 8000
                            floor = min(
                                energy(i) for i in range(center - 800, center + 800, 8)
                            )
                            self.assertGreater(floor, reference * 0.5, join)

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
