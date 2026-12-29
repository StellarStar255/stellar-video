import { ref, computed } from "vue/dist/vue.esm-bundler.js";
import { get, set } from "idb-keyval";

function language(code) {
  if (!code || code === "und") return "未标明语言";
  try {
    return new Intl.DisplayNames(["zh-CN"], { type: "language" }).of(code);
  } catch {
    return code;
  }
}
function decode(bytes) {
  try {
    return new TextDecoder("utf-8", { fatal: true }).decode(bytes);
  } catch {
    return new TextDecoder("gb18030").decode(bytes);
  }
}
function seconds(text) {
  return text
    .trim()
    .replace(",", ".")
    .split(":")
    .reduce((n, x) => 60 * n + Number(x), 0);
}
export function cues(text, offset = 0) {
  const result = [];
  function add(a, b, s) {
    const start = seconds(a) + offset,
      end = seconds(b) + offset;
    if (end > start)
      result.push({
        start,
        end,
        text: s
          .replace(/\{\\[^}]*\}/g, "")
          .replace(/\\[Nn]/g, "\n")
          .replace(/<[^>]*>/g, "")
          .replace(/&lt;/g, "<")
          .replace(/&gt;/g, ">")
          .replace(/&amp;/g, "&")
          .trim(),
      });
  }
  text = text.replace(/\r\n?/g, "\n");
  if (/^Dialogue:/im.test(text) && /^\[Events\]/im.test(text)) {
    for (const line of text.split("\n")) {
      if (!/^Dialogue:/i.test(line)) continue;
      const fields = line.split(",");
      if (fields.length >= 10)
        add(fields[1], fields[2], fields.slice(9).join(","));
    }
  } else {
    for (const block of text.split(/\n[ \t]*\n/)) {
      const m = block.match(
        /^[ \t]*([\d:,.]{4,16})[ \t]*-->[ \t]*([\d:,.]{4,16})[^\n]*\n([\s\S]+)/m,
      );
      if (m) add(m[1], m[2], m[3]);
    }
  }
  return result;
}

export function useTracks(api, url, notice) {
  const audio = ref(0),
    sounds = ref([]),
    subs = ref([]),
    main = ref(""),
    second = ref(""),
    delay = ref(0),
    font = ref(24);
  const lines = ref(["", ""]),
    panel = ref(false),
    target = ref(null),
    warning = ref("");

  let localKey = "",
    path = "",
    generation = 0,
    slots = [],
    video = null,
    pending = Promise.resolve();
  function clear() {
    generation++;
    finder.value = busy.value = online.value = false;
    hits.value = [];
    feedback.value = "";
    target.value = null;
    panel.value = false;
    warning.value = "";
    video = null;
    path = "";
    slots = [];
    lines.value = ["", ""];
    audio.value = 0;
    sounds.value = [];
    subs.value = [];
    main.value = second.value = "";
  }
  async function load(file) {
    clear();
    path = file;
    const id = generation;
    await pending;
    const info = await api(url("audio-info", file)).catch(() => null);
    if (id !== generation) return;
    if (!info?.audio) {
      notice.value = "读取音轨和字幕失败，可重新打开视频重试";
      return;
    }
    localKey = info.localKey || file;
    online.value = info.online;
    query.value = suggest(file);
    const saved = info.choice;
    sounds.value = info.audio.map((a) => ({
      ...a,
      label:
        "音轨 " +
        (a.index + 1) +
        " · " +
        language(a.lang) +
        " · " +
        a.codec.toUpperCase() +
        (a.layout ? " · " + ({"1.0":"单声道", "2.0":"2.0 立体声", "5.1":"5.1 环绕声", "7.1":"7.1 环绕声"}[a.layout] || a.layout) : ""),
    }));
    audio.value = sounds.value[saved?.audio]?.index ?? 0;
    subs.value = [
      ...info.embedded.map((t) => ({
        id: "s:" + t.index,
        index: t.index,
        disabled: !t.text,
        label:
          "内嵌 " +
          (t.index + 1) +
          " · " +
          language(t.lang) +
          (t.text ? "" : " · 暂不支持 " + t.codec),
      })),
      ...(info.shared || []).map((t) => ({
        id: t.id,
        label: "NAS · " + t.name,
      })),
      ...info.external.map((p) => ({
        id: "e:" + p,
        path: p,
        label: "外挂 · " + p.split("/").pop(),
      })),
    ];
    const local = await get("stellar:" + localKey).catch(() => null);
    if (id !== generation) return;
    if (local) subs.value.push(...local.items);
    const valid = (k) =>
      subs.value.some((s) => !s.disabled && s.id === k) ? k : "";
    const preferred = local?.selection
      ? {
          main: local.selection.main?.startsWith("l:")
            ? local.selection.main
            : saved?.main,
          second: local.selection.second?.startsWith("l:")
            ? local.selection.second
            : saved?.second,
        }
      : saved;
    main.value = preferred
      ? valid(preferred.main)
      : subs.value.find((t) => !t.disabled)?.id || "";
    second.value = valid(preferred?.second);
    delay.value = saved?.delay ?? 0;
    font.value = saved?.font ?? 24;
    return info;
  }
  function save() {
    const file = path,
      storageKey = localKey,
      id = generation;
    warning.value = "";
    if (main.value === second.value) second.value = "";
    delay.value = Math.min(120, Math.max(-120, Number(delay.value) || 0));
    const opt = {
      path: file,
      audio: audio.value,
      main: main.value,
      second: second.value,
      delay: delay.value,
      font: font.value,
    };
    const localItems = subs.value
      .filter((t) => t.id.startsWith("l:"))
      .map((t) => ({ ...t }));
    const local = opt.main.startsWith("l:") || opt.second.startsWith("l:");
    pending = pending
      .then(async () => {
        if (localItems.length)
          await set("stellar:" + storageKey, {
            items: localItems,
            selection: local ? opt : null,
          }).catch(() => {
            if (generation === id) warning.value = "浏览器未能记住本地字幕";
          });
        await api("/choice", {
          ...opt,
          main: opt.main.startsWith("l:") ? "" : opt.main,
          second: opt.second.startsWith("l:") ? "" : opt.second,
        });
      })
      .catch(() => {
        if (generation === id) warning.value = "选择保存失败，请检查连接";
      });
    draw();
  }
  const finder = ref(false),
    online = ref(false),
    busy = ref(false),
    hits = ref([]),
    query = ref(""),
    lang = ref("zh-cn,zh-tw,en"),
    feedback = ref("");
  const selectedLocal = computed(() =>
    subs.value.filter(
      (t) => t.id.startsWith("l:") && [main.value, second.value].includes(t.id),
    ),
  );
  function parameters() {
    const raw = query.value.trim();
    const year = raw.match(/\b(?:19|20)\d\d\b/),
      episode = raw.match(/S(\d{1,3})E(\d{1,4})/i);
    const title = raw
      .replace(year?.[0] || "", "")
      .replace(episode?.[0] || "", "")
      .trim();
    return {
      query: title || raw,
      lang: lang.value,
      ...(year && title ? { year: +year[0] } : {}),
      ...(episode
        ? { season_number: +episode[1], episode_number: +episode[2] }
        : {}),
    };
  }
  function suggest(file) {
    return file
      .split("/")
      .pop()
      .replace(/\.[^.]+$/, "")
      .replace(/^\[[^\]]+\]/, "")
      .replace(/[._]+/g, " ")
      .replace(/[(（-]((?:19|20)\d\d)[）)]?/g, " $1 ")
      .replace(
        /第([一二三四五六七八九十])季第?(\d+)集?/,
        (_, season, episode) =>
          " S" + " 一二三四五六七八九十".indexOf(season) + "E" + episode,
      )
      .replace(
        /(?:\b(?:480p|720p|1080[pi]|2160p|4K|BluRay|WEB-DL|HD1080P|x26[45]|HEVC)\b|蓝光|国粤双语|国语中字).*$/i,
        "",
      )
      .replace(/第([0-9]+)季第?(\d+)集?/, " S$1E$2")
      .replace(/\s+/g, " ")
      .trim()
      .slice(0, 160);
  }
  function addText(name, text) {
    if (!cues(text).length)
      throw Error("无法解析此字幕，请选择 SRT、ASS 或 VTT 文件");
    if (text.includes("\0")) throw Error("无法读取字幕编码，请先转为 UTF-8");
    const key = "l:" + name;
    subs.value = subs.value.filter((t) => t.id !== key);
    subs.value.push({ id: key, text, label: "本地 · " + name });
    if (!main.value || main.value === key) main.value = key;
    else second.value = key;
    slots = [];
    save();
    feedback.value =
      "已加载到" + (main.value === key ? "主" : "副") + "字幕，仅此浏览器可用";
  }
  async function localFile(e) {
    const files = Array.from(e.dataTransfer?.files || e.target.files || []),
      id = generation;
    if (!e.dataTransfer) e.target.value = "";
    if (!files.length || !path || !video) return;
    finder.value = false;
    panel.value = true;
    try {
      for (const f of files) {
        if (!/\.(srt|ass|vtt)$/i.test(f.name))
          throw Error("请拖入 SRT、ASS 或 VTT 字幕，压缩包请先解压");
        if (f.size > 5000000) throw Error("字幕文件不能超过 5 MB");
        const text = decode(await f.arrayBuffer());
        if (id !== generation) return;
        addText(f.name, text);
      }
    } catch (err) {
      if (id === generation) warning.value = err.message;
    }
  }
  async function action(fn) {
    if (busy.value) return;
    busy.value = true;
    warning.value = feedback.value = "";
    const id = generation;
    try {
      await fn(() => id === generation);
    } catch (err) {
      if (id === generation) warning.value = err.message;
    } finally {
      if (id === generation) busy.value = false;
    }
  }
  function shareSub(item) {
    return action(async (current) => {
      const shared = await api("/captions/save", {
        path,
        name: item.id.slice(2),
        text: item.text,
      });
      if (!current()) return;
      if (!subs.value.some((t) => t.id === shared.id))
        subs.value.push({ id: shared.id, label: "NAS · " + shared.name });
      if (main.value === item.id) main.value = shared.id;
      if (second.value === item.id) second.value = shared.id;
      save();
      feedback.value = "已保存到 NAS，其他设备可选用";
    });
  }
  function subLanguage(x) {
    return { "zh-cn": "简中", "zh-tw": "繁中", en: "英文" }[x] || x;
  }
  function searchSubs() {
    return action(async (current) => {
      hits.value = [];
      const items = await api("/captions/search", parameters());
      if (!current()) return;
      const original = path.split("/").pop().toLowerCase();
      const score = (x) =>
        (x.lang === "zh-cn" ? 40 : x.lang === "zh-tw" ? 30 : 0) +
        (/双语|中英|bilingual/i.test(x.label) ? 10 : 0) +
        (x.auto ? -12 : 0) +
        (
          x.label
            .toLowerCase()
            .match(/1080p|720p|2160p|bluray|web-dl|x26[45]/g) || []
        ).filter((t) => original.includes(t)).length *
          3;
      hits.value = items.sort(
        (a, b) => score(b) - score(a) || b.downloads - a.downloads,
      );
      if (!items.length)
        feedback.value = "未找到匹配字幕，试试原片名或去掉年份";
    });
  }
  function getSub(hit) {
    return action(async (current) => {
      const { text } = await api("/captions/download", {
        file_id: hit.file_id,
      });
      if (!current()) return;
      addText(
        subLanguage(hit.lang) +
          " · " +
          hit.label.replace(/[\\/\x00-\x1f]/g, "-") +
          " (" +
          hit.file_id +
          ").srt",
        text,
      );
      finder.value = false;
      const end = cues(text).reduce((a, x) => Math.max(a, x.end), 0);
      if (
        video &&
        Number.isFinite(video.duration) &&
        Math.abs(video.duration - end) > Math.max(300, video.duration * 0.12)
      )
        feedback.value += "。字幕时长与影片差异较大，请核对版本";
    });
  }
  async function fetchCues(item, window) {
    if (item.text) return cues(item.text);
    const embedded = item.index != null;
    const src = item.id.startsWith("n:")
      ? url("captions/text", path) + "&id=" + encodeURIComponent(item.id)
      : embedded
        ? url("embedded", path) + "&index=" + item.index + "&start=" + window
        : url("subtitle", item.path);
    const r = await fetch(src);
    if (!r.ok) throw Error();
    const list = cues(
      decode(await r.arrayBuffer()),
      embedded ? Math.max(window - 30, 0) : 0,
    );
    if (!list.length && !embedded) throw Error();
    return list;
  }
  function draw() {
    if (!video) return;
    const time = video.currentTime - delay.value;
    [main.value, second.value].forEach((key, i) => {
      const item = subs.value.find((t) => t.id === key);
      if (!item) {
        slots[i] = null;
        lines.value[i] = "";
        return;
      }
      const window =
        item.index != null ? Math.floor(Math.max(0, time) / 120) * 120 : 0;
      let slot = slots[i];
      if (!slot || slot.key !== key || slot.window !== window) {
        const prev =
          slot?.key === key && slot.window + 120 === window ? slot.list : [];
        slot = slots[i] = { key, window, list: prev };
        fetchCues(item, window)
          .then((list) => {
            if (slots[i] !== slot) return;
            slot.list = list;
            draw();
          })
          .catch(() => {
            if (slots[i] === slot) warning.value = "字幕读取失败，请重新选择";
          });
      }
      lines.value[i] = slot.list
        .filter((t) => t.start <= time && time < t.end)
        .map((t) => t.text)
        .join("\n");
    });
  }
  function bind(player) {
    target.value = player.video.closest(".art-video-player");
    video = player.video;
    video.addEventListener("timeupdate", draw);
    video.addEventListener("seeked", draw);
    draw();
  }
  return {
    audio,
    sounds,
    subs,
    main,
    second,
    delay,
    font,
    lines,
    panel,
    target,
    warning,
    save,
    localFile,
    selectedLocal,
    shareSub,
    finder,
    online,
    busy,
    hits,
    subQuery: query,
    subLang: lang,
    feedback,
    searchSubs,
    getSub,
    subLanguage,
    clear,
    load,
    bind,
  };
}
