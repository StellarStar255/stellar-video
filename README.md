# Stellar Video

[简体中文](README.zh-CN.md) · [Changelog](CHANGELOG.md) · [Security](SECURITY.md) · [Apple clients](apple/README.md)

A lightweight, self-hosted video player for your NAS. Point it at a folder and open it in a browser. Files stay in your directory structure, and thumbnails are generated on demand.

![Stellar Video showing eight original landscape clips](docs/library.png)

## Pick up where you left off

- Browse folders, filter the current list, favorite clips and preview frames along the timeline.
- Return to a watched video by recognizing the frame where you paused. Playback progress is shared across devices.
- Direct play uses the original file. Compatibility mode uses FFmpeg to transcode in six-second segments up to 720p. High-bitrate sources can exceed the CPU capacity of a small NAS.
- Switch audio tracks, load two subtitle tracks and adjust font size or timing. Shift sound up to two seconds in either direction in 10 ms steps. Your browser remembers the offset for each video and audio track.
- Choose a language with **音轨** and check the source layout (1.0, 2.0, 5.1 or 7.1). **声道输出** defaults to automatic. Select stereo for headphones, send either side to both ears for split-language recordings, or mix both sides to mono. The choice is saved per video and track on this device. A mono source still sounds identical in both ears.
- Copy a link to the selected video. The link includes the filename and still requires library access.

![Audio and subtitle controls with English and Chinese captions](docs/player.png)

The interface is currently in Simplified Chinese. Both screenshots use synthetic clips.

## Start with Docker Compose

Use Docker Compose v2 or newer on a host with a media directory. In the project directory, run these commands as a non-root user.

```sh
mkdir -p data
cp -n .env.example .env
chmod 600 .env
id -u
id -g
openssl rand -hex 24
```

Edit `.env`. Set `APP_UID` and `APP_GID` to the two IDs above, `VIDEO_DIR` to an absolute path to your videos and `ACCESS_CODE` to the random value. This user needs read access to the videos and write access to `data/`.

```sh
docker compose up -d --build
```

Open [localhost:18770](http://localhost:18770) on the host. Enter **the ACCESS_CODE from .env** in the field marked 播放器访问码. To change it, edit the file and run `docker compose up -d --force-recreate`. A new code invalidates previous sessions.

The port binds to loopback and media is mounted read-only. For remote access use a trusted private tunnel or HTTPS reverse proxy. Add the browser-facing hostnames or IPv4 addresses to `HOSTS` separated by commas, without ports. Keep the service off the public internet.

**One code grants access to the entire library.** Users share history, favorites, saved subtitle tracks and enabled write permissions. There are no per-video guest accounts. Back up `data/` before upgrades.

## Playback tips

Press Space to pause, the arrow keys to seek, F for fullscreen and Esc to go back. Choose 兼容转码 for compatibility playback if the original has no sound or picture.

Drop an SRT, ASS or VTT file onto the video or use 音轨与字幕 → 加载本地字幕. Files stay in this browser until you save them to the NAS. For automatic matching, put files such as `Lake.mp4` and `Lake.zh.srt` together. Image subtitles and ASS styling are unsupported.

Online search is opt-in. The web link sends the search terms to Bing. To search and download inside the player, save your [OpenSubtitles API key](https://www.opensubtitles.com/en/consumers) in `data/opensubtitles.key`, readable only by the service account, then reopen the video. Requests send the title, year, episode and language to the provider. Quotas are shared.

Rename is disabled by default. On supported Linux or macOS hosts, enabling `ALLOW_RENAME=1` and granting write access allows **every viewer** to rename videos and matching subtitle files. In Compose both the environment and the media mount must be changed. Preview before confirming, and use undo if needed.

## Develop locally

Install Node.js 22, Python 3.12+, FFmpeg with libx264, and ffprobe. Run in the repository root.

```sh
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements.txt httpx
npm ci
npm run build
npm test
export MEDIA="$HOME/Movies"
export ACCESS_CODE="$(openssl rand -hex 24)"
printf '%s\n' "$ACCESS_CODE"
python -m uvicorn server:app --host 127.0.0.1 --port 18770 --no-access-log
```

Use an existing media directory. Separate multiple directories with colons and choose unique final folder names. The state directory defaults to `data/`. The direct Python command uses shell variables, whereas Compose reads `.env`.

## License

[MIT](LICENSE) for Stellar Video. See [third-party notices](static/THIRD-PARTY-NOTICES.txt) for the browser bundle. Docker builds install FFmpeg separately from Debian packages.
