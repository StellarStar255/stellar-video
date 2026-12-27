# Stellar Video

[English](README.md) · [版本记录](CHANGELOG.md) · [安全说明](SECURITY.md) · [Apple 客户端](apple/README.md)

轻量、私有、即开即看。让 NAS 上的视频像本地视频一样好用。

按原来的文件夹浏览，打开目录时按需生成封面。看过的视频用上次看到的画面做封面，换设备也可以接着看。

![视频库中的八段合成风景短片](docs/library.png)

## 用 Docker Compose 启动

使用 Docker Compose v2 或更高版本。用普通用户在项目根目录执行以下命令。

```sh
mkdir -p data
cp -n .env.example .env
chmod 600 .env
id -u
id -g
openssl rand -hex 24
```

编辑隐藏文件 `.env`，填入下面的配置。

| 配置项 | 填写内容 |
| --- | --- |
| APP_UID 和 APP_GID | 上面两条 id 命令依次输出的数字。该用户需能读取视频并写入 data 目录 |
| VIDEO_DIR | 现有视频目录的绝对路径 |
| ACCESS_CODE | 上面生成的随机访问码 |
| HOSTS | 本机使用保留 localhost。跨设备访问时添加浏览器使用的主机名或 IPv4，以英文逗号分隔，不含端口 |

```sh
docker compose up -d --build
```

在服务所在电脑打开 [localhost:18770](http://localhost:18770)。

### 播放器访问码在哪里找？

打开项目目录中的 **`.env`**，复制 **`ACCESS_CODE=` 后面的值**。需要换码时，修改该值并执行 `docker compose up -d --force-recreate`，旧登录会失效。

**一个访问码能打开整个视频库。** 复制链接会带上影片名，接收者仍需登录。所有人共用观看记录、收藏、已保存的字幕和启用的写权限。仅想分享单部影片时，请勿把整个库的访问码交给对方。

容器默认只读挂载视频，仅监听本机回环地址。跨设备访问请使用受信任的私网隧道或 HTTPS 反向代理，避免直接暴露到公网。升级前备份 data 目录。

![播放器中的双语字幕和音轨面板，使用合成短片演示](docs/player.png)

## 使用

点击视频开始播放。右上角可展开选集、切换连播和收藏。空格暂停，方向键快进或后退，F 全屏，Esc 返回。鼠标移到进度条查看画面。播放器设置中可调倍速。点击画面右上角或视频下方的「音轨与字幕」，可以选择音轨、主副字幕、字号和字幕延迟。「音画同步」可提前或延后声音最多 2 秒，每次微调 10 毫秒。声音比画面快时选「延后」。浏览器按影片和音轨分别记忆偏移，点「恢复默认」清零。优先使用浏览器原生切换，否则由独立音频流跟随视频时钟，保留原画和已有缓冲。AAC 优先直接复制，其他音频按需转成 AAC。支持文本型内嵌字幕，暂不显示图形字幕或 ASS 特效。选择会按视频保存。可以拖入 SRT、VTT 或 ASS，也可以点击「加载本地字幕」。默认仅存于当前浏览器。点击「保存主字幕到 NAS」或「保存副字幕到 NAS」后，其他有权访问的设备也能选用，字幕存放在播放器数据库里，每部视频最多 20 份，每份 UTF-8 文本最多 5 MB。外挂字幕须与视频同目录，例如 lesson.mp4 和 lesson.zh.srt。

默认原画直放。浏览器无法解码视频或独立音频恢复失败时切换兼容模式，遇到无声或黑屏时可手动选择「兼容转码」。FFmpeg 按 6 秒分段软件转码，最高 720p。高码率或高分辨率文件可能跟不上播放速度。

## 重命名

在可写的视频库中，右键视频卡片或点击「⋯」选择「重命名」。键盘聚焦卡片时可按 F2。扩展名固定。点击「智能整理」生成建议，按 Enter 预览，检查视频和外挂字幕的新名称后点击「确认改名」。按 Esc 取消。顶部「撤销改名」可恢复当前浏览器上一次改名，原名被占用或文件已被修改时会拒绝撤销。

仅允许同目录改名。播放器每 20 秒更新一次使用状态，其他使用新版播放器的设备正在播放同一文件时会阻止改名。异常断开后可能需要等 65 秒。外部播放器和旧版标签页不发送状态。

默认关闭改名。支持安全改名的 Linux 或 macOS 主机可设置环境变量 `ALLOW_RENAME=1` 并授予视频目录写权限。使用 Compose 时还需将媒体卷改为可写。所有持有访问码的人都能改名，启用前请确认权限范围。

## 在线找字幕

在「音轨与字幕」中打开「在线找字幕」，核对片名和年份。剧集可填写 Sky S01E02。点击网页链接会将搜索词发送至 Bing，下载后如有压缩包，请先解压再拖入播放器。

播放器内搜索与下载需在 NAS 上设置 OPENSUBTITLES_API_KEY 或在 数据目录（Compose 默认 data）下放置仅服务账号可读的 opensubtitles.key。可从 [OpenSubtitles](https://www.opensubtitles.com/en/consumers) 获取密钥。文件方式保存后重新打开影片即可。密钥由所有已登录的播放器用户共用，下载受服务商配额限制。

点击搜索时将输入的片名、年份、季集和语言发给 OpenSubtitles。不会上传视频。优先展示中文和版本标签相近的结果，点击结果加载，本地预览后可另存到 NAS。字幕最后一行与片长相差较大时会提示，仍需自行确认同步情况。

## 本地开发

安装 Node.js 22、Python 3.12+、带 libx264 的 FFmpeg 和 ffprobe。进入项目根目录执行以下命令。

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

将 MEDIA 设为已有视频目录。多个目录以冒号分隔，末级目录名称要唯一。直接运行 Python 时从终端环境读取配置，访问码由上面的命令生成并显示。STATE 默认为 data。

## 许可证

项目采用 [MIT](LICENSE)。前端依赖见[第三方声明](static/THIRD-PARTY-NOTICES.txt)。Docker 构建时从 Debian 软件源单独安装 FFmpeg。
