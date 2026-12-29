import { useRename } from "./rename-ui.js";
import { soundRouter } from "./sound.js";
import { useTracks } from "./tracks.js";
import template from "./view.txt";
import {
  createApp,
  ref,
  computed,
  nextTick,
  watch,
} from "vue/dist/vue.esm-bundler.js";
import Artplayer from "artplayer";
import Hls from "hls.js";
import {
  Play,
  Search,
  ArrowLeft,
  ChevronRight,
  Grid2x2,
  List,
  Folder,
  Film,
  Star,
  FolderOpen,
  ListVideo,
  SkipBack,
  SkipForward,
  History,
  Library,
  Link2,
} from "lucide-vue-next";
Artplayer.LOG_VERSION = false;
Artplayer.PLAYBACK_RATE = [0.25, 0.5, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4];
const app = createApp({
  template,
  setup() {
    const dir = ref(""),
      mode = ref(""),
      q = ref(""),
      order = ref("asc"),
      compact = ref(false),
      busy = ref(false),
      error = ref(""),
      login = ref(false),
      code = ref("");
    const tabs = { "": "视频库", recent: "最近播放", star: "我的收藏" },
      icons = { "": "Library", recent: "History", star: "Star" };
    const entries = ref([]),
      parts = computed(() => (dir.value ? dir.value.split("/") : []));
    const parent = (s) => s.split("/").slice(0, -1).join("/"),
      up = computed(() => parent(dir.value));
    const filtered = computed(() =>
      entries.value.filter((f) =>
        f.name.toLowerCase().includes(q.value.toLowerCase()),
      ),
    );
    function sorted(items) {
      if (mode.value) return items;
      return items.sort((a, b) =>
        order.value === "size" && a.size
          ? b.size - a.size
          : (order.value === "desc" ? -1 : 1) *
            a.name.localeCompare(b.name, "zh", { numeric: true }),
      );
    }
    const folders = computed(() =>
        sorted(filtered.value.filter((f) => f.folder)),
      ),
      files = computed(() => sorted(filtered.value.filter((f) => !f.folder)));
    const url = (api, path) => "/" + api + "?path=" + encodeURIComponent(path);
    const size = (n) =>
      n >= 1073741824
        ? (n / 1073741824).toFixed(2) + " GB"
        : (n / 1048576).toFixed(1) + " MB";
    const clock = (n) =>
      [Math.floor(n / 3600), Math.floor(n / 60) % 60, Math.floor(n) % 60]
        .slice(n >= 3600 ? 0 : 1)
        .map((x) => String(x).padStart(2, "0"))
        .join(":");
    async function api(route, payload) {
      const r = await fetch(
        route,
        payload
          ? {
              method: "POST",
              headers: { "Content-Type": "application/json", "X-Stellar": "1" },
              body: JSON.stringify(payload),
              keepalive: !route.startsWith("/captions/"),
            }
          : {},
      );
      if (r.status === 401) login.value = true;
      if (
        !r.ok &&
        (route.startsWith("/captions/") || ["/rename", "/undo"].includes(route))
      ) {
        const detail = await r.json().catch(() => null);
        throw Error(
          typeof detail?.detail === "string"
            ? detail.detail
            : "操作失败，请检查文件名、连接或访问权限",
        );
      }
      if (!r.ok)
        throw Error(
          r.status === 401
            ? "访问码无效或已过期"
            : "无法读取，请检查网络或文件权限",
        );
      return r.status === 204 ? null : r.json();
    }
    let serial = 0,
      navigation = 0,
      copyTimer;
    const shareUrl = ref(""),
      copied = ref(false);
    function movieLocation(f, ident) {
      const name = f.name.replace(/\.[^.]+$/, "");
      return "/#watch/" + ident + "/" + encodeURIComponent(name);
    }
    async function copyLink() {
      const link = shareUrl.value;
      if (!link) return;
      try {
        if (navigator.clipboard?.writeText)
          await navigator.clipboard.writeText(link);
        else {
          const box = document.createElement("textarea");
          box.value = link;
          box.style.cssText = "position:fixed;left:0;top:0;opacity:0";
          document.body.append(box);
          try {
            box.select();
            if (!document.execCommand("copy")) throw Error();
          } finally {
            box.remove();
          }
        }
        if (shareUrl.value !== link) return;
        copied.value = true;
        clearTimeout(copyTimer);
        copyTimer = setTimeout(() => (copied.value = false), 1800);
      } catch {
        window.prompt("请手动复制影片链接", link);
      }
    }
    async function openLocation() {
      const seq = ++navigation;
      const match = location.hash.match(/^#watch\/([a-f0-9]{32})(?:\/|$)/);
      if (!match) {
        if (location.hash.startsWith("#watch"))
          history.replaceState(null, "", "/");
        return browse("");
      }
      try {
        const { path } = await api("/watch?movie_id=" + match[1]);
        if (seq !== navigation) return;
        if (!(await browse(parent(path))) || seq !== navigation) return;
        const file = files.value.find((x) => x.path === path);
        if (!file) throw Error();
        await play(file, false, false, false, true);
      } catch {
        if (seq !== navigation) return;
        if (login.value) {
          error.value = "输入访问码后继续打开影片";
          return;
        }
        history.replaceState(null, "", "/");
        await browse("");
        if (seq === navigation) error.value = "影片已移走、替换或链接已失效";
      }
    }
    async function browse(path, m = "") {
      const id = ++serial;
      busy.value = true;
      error.value = "";
      try {
        let list = await api(url("list", path) + "&mode=" + m);
        if (!path && !m && list.length === 1) {
          path = list[0].path;
          list = await api(url("list", path));
        }
        if (id !== serial) return;
        for (const item of list) item.coverMs = coverTime(item);
        entries.value = list;
        rename.capabilities();
        dir.value = path;
        mode.value = m;
        q.value = "";
        window.scrollTo(0, 0);
        return true;
      } catch (e) {
        if (id === serial) error.value = e.message;
      } finally {
        if (id === serial) busy.value = false;
      }
    }
    async function unlock() {
      try {
        await api("/login", { code: code.value });
        login.value = false;
        code.value = "";
        openLocation();
      } catch (e) {
        error.value = e.message;
      }
    }
    openLocation();
    const preview = ref(null),
      point = ref(0);
    let timer;
    function hover(f) {
      clearInterval(timer);
      preview.value = null;
      point.value = 0;
      if (f)
        timer = setInterval(() => {
          preview.value = f;
          point.value = (point.value % 9) + 1;
        }, 1100);
    }
    function cover(f) {
      const src = url("thumb", f.path);
      if (preview.value === f) return src + "&preview=" + point.value;
      const ms = f.coverMs;
      return ms == null ? src : src + "&frame_ms=" + ms;
    }
    function coverTime(f) {
      return (
        f.frame_ms ??
        (f.pos
          ? Math.round(f.pos * 1000)
          : f.seen && f.duration
            ? Math.max(0, Math.floor(f.duration * 1000) - 40)
            : null)
      );
    }
    function fallback(e) {
      if (e.target.src.includes("&preview=")) hover();
      else e.target.style.visibility = "hidden";
    }
    const current = ref(null),
      queue = ref([]),
      index = computed(() => queue.value.indexOf(current.value)),
      auto = ref(localStorage.auto !== "false"),
      side = ref(true),
      compat = ref(false),
      notice = ref("");
    const media = useTracks(api, url, notice);
    const { audio, panel } = media;
    const switching = ref(false);
    let switchTrack, router, syncTimer, syncKey;
    const audioOffset = ref(0);
    const channel = ref("auto");
    function savedChannel(n) {
      const saved = localStorage.getItem(syncKey + n + ":channel");
      return ["stereo", "left", "right", "mono"].includes(saved) ? saved : "auto";
    }
    async function changeChannel(event) {
      const select = event.target;
      if (switchTrack) await switchTrack(audio.value, false, true, audioOffset.value, select.value);
      select.value = channel.value;
    }
    function savedOffset(n) {
      const ms = Number(localStorage.getItem(syncKey + n));
      return Number.isInteger(ms) && ms % 10 === 0 && Math.abs(ms) <= 2000 ? ms : 0;
    }
    function adjustSound(value) {
      if (!switchTrack || switching.value) return;
      const ms = Math.max(-2000, Math.min(2000, Math.round(Number(value) / 10) * 10));
      if (!Number.isFinite(ms)) return;
      audioOffset.value = ms;
      clearTimeout(syncTimer);
      syncTimer = setTimeout(() => switchTrack(audio.value, false, true, ms), 300);
    }
    function warm() {
      if (panel.value)
        router?.prefetch(
          media.sounds.value.find((t) => t.index !== audio.value)?.index,
        );
    }
    watch(panel, warm);
    watch(auto, (v) => (localStorage.auto = v));
    let art,
      hls,
      epoch = 0,
      last = 0;
    async function favorite(f) {
      try {
        await api("/save", { path: f.path, star: !f.star });
        f.star = !f.star;
        if (mode.value === "star" && !f.star)
          entries.value = entries.value.filter((x) => x !== f);
      } catch (e) {
        error.value = notice.value = e.message;
      }
    }
    let shownTime = null,
      frameCallback,
      pendingSave = Promise.resolve();
    function persist(done = false) {
      if (!art || !current.value) return;
      const v = art.video,
        f = current.value;
      if (
        !Number.isFinite(v.duration) ||
        !v.duration ||
        v.seeking ||
        (!v.currentTime && !done && shownTime == null)
      )
        return;
      f.pos = done || v.ended ? 0 : v.currentTime;
      f.duration = v.duration;
      const time =
        shownTime != null && Math.abs(shownTime - v.currentTime) < 0.5
          ? shownTime
          : v.ended || done
            ? Math.max(0, v.duration - 0.04)
            : v.currentTime;
      f.frame_ms = Math.round(time * 1000);
      last = Date.now();
      const update = {
        path: f.path,
        pos: f.pos,
        duration: f.duration,
        frame_ms: f.frame_ms,
      };
      pendingSave = pendingSave
        .then(() => api("/save", update))
        .catch(() => (notice.value = "进度保存失败，请检查连接"));
    }
    const rename = useRename(
      api,
      entries,
      current,
      q,
      hover,
      () => pendingSave,
    );
    let heartbeat, playing;
    function startLease(path) {
      const session = Array.from(
        crypto.getRandomValues(new Uint32Array(4)),
      ).join("-");
      playing = { path, session };
      const ping = () =>
        api("/playing", { path, session })
          .then(({ movie_id }) => {
            if (
              playing?.session !== session ||
              current.value?.path !== path ||
              !movie_id
            )
              return;
            const address = movieLocation(current.value, movie_id);
            if (location.hash !== address.slice(1))
              history.replaceState(history.state, "", address);
            shareUrl.value = location.origin + address;
          })
          .catch(() => {});
      ping();
      heartbeat = setInterval(ping, 20000);
    }
    function endLease() {
      clearInterval(heartbeat);
      if (playing)
        api("/playing", { ...playing, release: true }).catch(() => {});
      playing = null;
    }
    window.addEventListener("pagehide", endLease);
    window.addEventListener("pageshow", () => {
      if (current.value && !playing) startLease(current.value.path);
    });
    function destroy() {
      endLease();
      if (current.value) current.value.coverMs = coverTime(current.value);
      epoch++;
      if (frameCallback != null)
        art?.video.cancelVideoFrameCallback?.(frameCallback);
      shownTime = null;
      frameCallback = null;
      clearTimeout(syncTimer);
      syncTimer = null;
      router?.destroy();
      router = null;
      media.clear();
      switchTrack = null;
      switching.value = false;
      hls?.destroy();
      hls = null;
      art?.destroy(true);
      art = null;
    }
    window.addEventListener("popstate", () => {
      navigation++;
      if (current.value) close(true);
      if (location.hash.startsWith("#watch/")) openLocation();
      else if (!entries.value.length) browse("");
    });
    function close(back = false) {
      if (back !== true) {
        if (history.state?.player) history.back();
        else history.replaceState(null, "", "/");
      }
      document.title = "Stellar Video";
      shareUrl.value = "";
      copied.value = false;
      persist();
      destroy();
      current.value = null;
      document.body.style.overflow = "";
      if (mode.value) {
        const generation = serial;
        pendingSave.then(() => {
          if (generation === serial && !current.value) browse("", mode.value);
        });
      }
    }
    function step(delta) {
      const f = queue.value[index.value + delta];
      if (f) play(f);
    }
    function changeAudio(e) {
      const n = Number(e.target.value);
      if (n === audio.value || !switchTrack) return;
      switchTrack(n);
    }
    function changeMode() {
      play(current.value, !compat.value, true);
    }
    async function play(
      f,
      convert = false,
      retry = false,
      audioFallback = false,
      fromLink = false,
    ) {
      navigation++;
      hover();
      if (!current.value) {
        queue.value = [...files.value];
        if (!fromLink) history.pushState({ player: true }, "", "/#watch");
      }
      if (retry && current.value === f && art?.video.currentTime > 0)
        f.pos = art.video.currentTime;
      if (!retry && !art?.video.ended) persist();
      destroy();
      const id = epoch;
      if (!fromLink && current.value?.path !== f.path)
        history.replaceState(history.state, "", "/#watch");
      shareUrl.value = "";
      copied.value = false;
      document.title = f.name + " · Stellar Video";
      current.value = f;
      startLease(f.path);
      notice.value = "";
      const info = await media.load(f.path);
      if (epoch !== id) return;

      syncKey = "stellar:audioOffset:" + (info?.localKey || f.path) + ":";
      audioOffset.value = savedOffset(audio.value);
      channel.value = savedChannel(audio.value);
      compat.value = convert;
      notice.value = audioFallback
        ? "浏览器未解码音轨，已切换兼容转码 · 最高 720p"
        : convert
          ? "兼容模式 · NAS 按需转码，最高 720p"
          : "";

      document.body.style.overflow = "hidden";
      await nextTick();
      if (epoch !== id) return;
      const resume = f.pos || 0;
      last = Date.now();
      const baseTrack = convert ? audio.value : 0;
      const baseOffset = convert ? audioOffset.value : 0;
      const baseChannel = convert ? channel.value : "auto";
      const soundParams = (ms, output) =>
        (ms ? "&offset_ms=" + ms : "") + (output === "auto" ? "" : "&channel=" + output);
      const source = () => url("play.m3u8", f.path) + "&audio=" + baseTrack + soundParams(baseOffset, baseChannel);
      function attach(video, src, start = 0) {
        if (Hls.isSupported()) {
          const instance = (hls = new Hls({
            maxBufferLength: 12,
            maxMaxBufferLength: 18,
            startPosition: start,
          }));
          instance.on(Hls.Events.ERROR, (_, d) => {
            if (instance === hls && d.fatal) failed();
          });
          instance.loadSource(src);
          instance.attachMedia(video);
        } else video.src = src;
      }
      function failed() {
        if (id !== epoch) return;
        if (!convert) play(f, true, true);
        else {
          switching.value = false;
          notice.value = "兼容播放失败，请检查文件或切回原画重试";
          media.warning.value = notice.value;
        }
      }
      const player = (art = new Artplayer({
        container: "#player",
        url: convert ? source() : url("stream", f.path),
        type: convert ? "m3u8" : "mp4",
        lang: "zh-cn",
        theme: "#51dbc2",
        pip: true,
        setting: true,
        hotkey: true,
        screenshot: true,
        playbackRate: true,
        fullscreen: true,
        fullscreenWeb: true,
        fastForward: true,
        subtitleOffset: false,
        moreVideoAttr: { playsInline: true },
        customType: {
          m3u8(video, src) {
            attach(video, src, resume);
          },
        },
      }));
      const v = player.video;
      media.bind(player);
      function presented(_, frame) {
        if (id !== epoch) return;
        shownTime = frame.mediaTime;
        frameCallback = v.requestVideoFrameCallback(presented);
      }
      frameCallback = v.requestVideoFrameCallback?.(presented);
      v.addEventListener("seeking", () => {
        if (id === epoch) shownTime = null;
      });

      let separate = false;
      function soundFailure() {
        if (id !== epoch) return;
        if (!convert) play(f, true, true, true);
        else media.warning.value = "音轨加载失败，请重新选择";
      }
      const mixer = (router = soundRouter(
        v,
        (n, ms, output) => url("sound.m3u8", f.path) + "&audio=" + n + soundParams(ms, output),
        baseTrack,
        soundFailure,
        baseOffset,
        convert,
        baseChannel,
      ));
      switchTrack = async (n, force = false, remember = true, ms = savedOffset(n), output = savedChannel(n)) => {
        if (switching.value || id !== epoch) return;
        clearTimeout(syncTimer);
        syncTimer = null;
        switching.value = true;
        media.warning.value = "";
        try {
          await mixer.select(
            n,
            force ||
              (!convert &&
                n === 0 &&
                v.webkitAudioDecodedByteCount === 0 &&
                v.webkitVideoDecodedByteCount > 0),
            ms,
            output,
          );
          if (id !== epoch) return;
          separate = force || n !== baseTrack || ms !== baseOffset || output !== baseChannel;
          channel.value = output;
          audioOffset.value = ms;
          const changedTrack = n !== audio.value;
          audio.value = n;
          if (remember && changedTrack) media.save();
          if (remember && !changedTrack) {
            try {
              if (output === "auto") localStorage.removeItem(syncKey + n + ":channel");
              else localStorage.setItem(syncKey + n + ":channel", output);
              if (ms) localStorage.setItem(syncKey + n, String(ms));
              else localStorage.removeItem(syncKey + n);
            } catch {
              media.warning.value = "声音设置已应用，当前浏览器无法记住设置。";
            }
          }
          notice.value = convert
            ? "兼容模式 · 最高 720p"
            : separate
              ? "原画播放 · 独立音轨"
              : "";
          warm();
        } catch {
          if (id !== epoch) return;
          audioOffset.value = savedOffset(audio.value);
          if (force || !remember) soundFailure();
          else {
            const select = media.target.value?.querySelector(".pickbox select");
            if (select) select.value = String(audio.value);
            media.warning.value =
              "切换失败，已保留原音轨。可重试或选择兼容转码。";
          }
        } finally {
          if (epoch === id) switching.value = false;
        }
      };
      v.addEventListener(
        "playing",
        () => {
          // A user adjustment made while the initial resume seek was
          // buffering must win over the saved setting.
          if (id !== epoch || syncTimer != null) return;
          if (audio.value !== baseTrack || audioOffset.value !== baseOffset || channel.value !== baseChannel)
            switchTrack(audio.value, false, false);
          else warm();
        },
        { once: true },
      );
      // Some browsers play the video track without raising a media error
      // when the audio codec is unsupported. Never infer this from loudness.
      if (!convert && !retry) {
        v.addEventListener(
          "playing",
          async () => {
            const meta = info;
            if (!meta?.codecs?.length || epoch !== id) return;
            const checkAudio = () => {
              if (
                convert ||
                separate ||
                switching.value ||
                epoch !== id ||
                v.played.length === 0
              )
                return;
              if (
                v.webkitAudioDecodedByteCount > 0 ||
                v.audioTracks?.length > 0 ||
                v.mozHasAudio === true
              ) {
                v.removeEventListener("timeupdate", checkAudio);
                return;
              }
              let played = 0;
              for (let i = 0; i < v.played.length; ++i)
                played += v.played.end(i) - v.played.start(i);
              if (played < 1 || v.paused || v.seeking || v.muted || !v.volume)
                return;
              v.removeEventListener("timeupdate", checkAudio);
              if (
                v.webkitAudioDecodedByteCount === 0 ||
                v.audioTracks?.length === 0 ||
                v.mozHasAudio === false
              )
                switchTrack(audio.value, true, false);
            };
            v.addEventListener("timeupdate", checkAudio);
            checkAudio();
          },
          { once: true },
        );
      }
      v.addEventListener("error", failed, { once: true });
      v.addEventListener(
        "loadedmetadata",
        () => {
          if (epoch !== id) return;
          if (resume > 0 && resume < v.duration - 1) v.currentTime = resume;
          player.playbackRate = Number(localStorage.speed) || 1;
          v.play().catch(() => {
            if (epoch === id) notice.value = "点击画面开始播放";
          });
        },
        { once: true },
      );
      v.addEventListener("ratechange", () => {
        if (epoch === id && !prior && v.readyState > 0)
          localStorage.speed = v.playbackRate;
      });
      v.ontimeupdate = () => {
        if (id === epoch && !v.paused && Date.now() - last > 8000) persist();
      };
      v.onpause = () => {
        if (!switching.value && id === epoch && !v.ended) persist();
      };
      v.onended = () => {
        if (id === epoch) {
          persist(true);
          if (auto.value) step(1);
        }
      };
      v.onplaying = () => {
        if (notice.value.startsWith("点击")) notice.value = "";
      };
      let hold, prior;
      v.addEventListener("pointerdown", (e) => {
        if (e.pointerType !== "mouse" || v.paused || e.button !== 0) return;
        hold = setTimeout(() => {
          prior = v.playbackRate;
          v.playbackRate = Math.max(2, prior);
          player.notice.show = "加速播放";
        }, 450);
      });
      function release() {
        clearTimeout(hold);
        if (prior) {
          v.playbackRate = prior;
          prior = null;
          player.notice.show = "恢复播放速度";
        }
      }
      v.addEventListener(
        "click",
        (e) => {
          if (prior) {
            e.stopImmediatePropagation();
            release();
          }
        },
        true,
      );
      v.addEventListener("pointerup", () => setTimeout(release, 80));
      v.addEventListener("pointerleave", release);
      const box = document.querySelector("#player");
      box.onwheel = (e) => {
        e.preventDefault();
        player.volume = Math.max(
          0,
          Math.min(1, player.volume - Math.sign(e.deltaY) * 0.05),
        );
      };
      const progress = box.querySelector(".art-control-progress");
      if (progress) {
        const img = document.createElement("img");
        img.className = "scrub";
        progress.closest(".art-video-player").append(img);
        let delay;
        progress.onmousemove = (e) => {
          const r = progress.getBoundingClientRect(),
            x = e.clientX - r.left;
          clearTimeout(delay);
          if (Number.isFinite(v.duration))
            delay = setTimeout(() => {
              img.src =
                url("thumb", f.path) +
                "&t=" +
                Math.floor((x / r.width) * v.duration);
              img.style.left =
                Math.max(0, Math.min(box.clientWidth - 160, x - 80)) + "px";
              img.style.display = "block";
            }, 200);
        };
        progress.onmouseleave = () => {
          clearTimeout(delay);
          img.style.display = "none";
        };
      }
    }
    window.addEventListener("pagehide", () => persist());
    document.addEventListener("visibilitychange", () => {
      if (document.hidden) persist();
    });
    window.addEventListener("keydown", (e) => {
      if (e.key === "Escape" && panel.value) {
        panel.value = false;
        return;
      }
      if (!art || e.target.matches("input,select")) return;
      if (e.key === "Escape" && !art.fullscreen && !art.fullscreenWeb) close();
      if (e.key.toLowerCase() === "f") art.fullscreen = !art.fullscreen;
    });
    return {
      ...rename,
      shareUrl,
      copied,
      copyLink,
      tabs,
      icons,
      dir,
      parts,
      up,
      parent,
      q,
      mode,
      order,
      compact,
      busy,
      error,
      login,
      code,
      unlock,
      browse,
      filtered,
      folders,
      files,
      url,
      clock,
      size,
      preview,
      point,
      hover,
      cover,
      fallback,
      current,
      queue,
      index,
      side,
      auto,
      compat,
      notice,
      ...media,
      switching,
      audioOffset,
      adjustSound,
      channel,
      changeChannel,
      changeAudio,
      changeMode,
      play,
      step,
      close,
      favorite,
    };
  },
});
for (const [name, icon] of Object.entries({
  Play,
  Search,
  ArrowLeft,
  ChevronRight,
  Grid2x2,
  List,
  Folder,
  Film,
  Star,
  FolderOpen,
  ListVideo,
  SkipBack,
  SkipForward,
  History,
  Library,
  Link2,
}))
  app.component(name, icon);
app.mount("#app");
