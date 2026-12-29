import Hls from "hls.js";
import { alignedRate, needsAudioSeek } from "./sync.mjs";

// The existing video stays the clock, including while its source is HLS.
// Route its original sound through a gain node so the player's mute button
// and volume slider keep their normal meaning when a second track is active.
export function soundRouter(video, playlist, original, onFailure, originalOffset = 0, muxed = false, originalChannel = "auto") {
  let context,
    gain,
    active,
    spare,
    requested,
    destroyed = false,
    stalled = false,
    originalSilent = false;
  const managed = !!window.ManagedMediaSource;
  const events = new AbortController();
  const listen = (name, fn) =>
    video.addEventListener(name, fn, { signal: events.signal });
  function close(item) {
    if (!item) return;
    item.player?.destroy();
    item.el.pause();
    item.el.removeAttribute("src");
    item.el.load();
    item.el.remove();
  }
  function route() {
    if (!gain) {
      context = new AudioContext();
      gain = context.createGain();
      context
        .createMediaElementSource(video)
        .connect(gain)
        .connect(context.destination);
    }
    if (context.state === "suspended") context.resume().catch(() => {});
  }
  function create(n, offset = 0, channel = "auto") {
    const el = document.createElement("audio");
    el.hidden = true;
    el.muted = true;
    el.preload = "auto";
    document.body.append(el);
    const item = { el, n, offset, channel };
    function error() {
      if (item === active || item === requested) fail();
      else if (item === spare) {
        spare = null;
        close(item);
      }
    }
    el.addEventListener("error", error, { once: true });
    if (Hls.isSupported()) {
      const player = (item.player = new Hls({
        startPosition: video.currentTime,
        maxBufferLength: 16,
        maxMaxBufferLength: 24,
        backBufferLength: 12,
        enableWorker: false,
      }));
      player.on(Hls.Events.ERROR, (_, d) => {
        if (d.fatal) error();
      });
      player.loadSource(playlist(n, offset, channel));
      player.attachMedia(el);
    } else el.src = playlist(n, offset, channel);
    el.addEventListener(
      "loadedmetadata",
      () => {
        el.currentTime = video.currentTime;
      },
      { once: true },
    );
    el.addEventListener("seeked", sync);
    el.addEventListener("canplay", sync);
    el.addEventListener("playing", sync);
    return item;
  }
  function prefetch(n) {
    if (
      destroyed ||
      requested ||
      n === undefined ||
      n === original ||
      active?.n === n ||
      spare?.n === n ||
      !video.readyState
    )
      return;
    if (!muxed && video.audioTracks?.length > n) return;
    const old = spare;
    spare = null;
    close(old);
    spare = create(n);
  }
  function volume() {
    if (active) {
      active.el.volume = video.volume;
      active.el.muted = video.muted;
    }
  }
  function swap(item) {
    if (active) {
      active.el.muted = true;
      active.el.pause();
      const old = spare;
      spare = active;
      close(old);
    }
    active = item;
    if (gain) gain.gain.value = item ? 0 : 1;
    volume();
  }
  function fail() {
    if (destroyed) return;
    const pending = requested;
    requested = null;
    if (pending) {
      close(pending);
      pending.reject();
    } else if (active) {
      swap(null);
      close(spare);
      spare = null;
      onFailure();
    }
  }
  function sync() {
    if (destroyed) return;
    // Keep the audible track following seeks while a replacement buffers.
    if (active) align(active);
    if (requested) align(requested);
  }
  function align(item) {
    const el = item.el;
    if (item === requested && performance.now() > item.deadline) {
      fail();
      return;
    }
    if (video.seeking || stalled || video.paused || video.ended) {
      if (!el.paused) el.pause();
      if (video.seeking || stalled) return;
    }
    if (
      !el.readyState ||
      el.seeking ||
      (el.ended && video.duration - video.currentTime < 0.3)
    )
      return;
    const diff = el.currentTime - video.currentTime;
    const rate = video.playbackRate;
    // Use a seek for discontinuities only. Repeated seeks on slow sources
    // can keep invalidating a pending decode before it ever starts.
    const now = performance.now();
    if (needsAudioSeek(item, video, diff, now, managed)) {
      item.lastSeek = now;
      item.target = video.currentTime;
      // Give the audio decoder a short head start after discontinuities.
      const lead = video.paused || video.ended ? 0 : rate * (managed ? 0.08 : 0.024);
      el.currentTime = Math.min(item.target + lead, el.duration || Infinity);
      return;
    }
    const desired = alignedRate(rate, diff, el.playbackRate, managed);
    if (el.playbackRate !== desired) el.playbackRate = desired;
    if (!video.paused && !video.ended && el.paused && !item.starting) {
      item.starting = true;
      el.play()
        .catch((e) => {
          if (
            e.name !== "AbortError" &&
            (item === active || item === requested)
          )
            fail();
        })
        .finally(() => (item.starting = false));
      return;
    }
    if (
      item === requested &&
      el.readyState >= 2 &&
      (video.paused || (!el.paused && el.readyState >= 3))
    ) {
      requested = null;
      swap(item);
      item.resolve();
    }
  }
  async function select(n, force = false, offset = 0, channel = "auto") {
    if (destroyed || requested) throw Error();
    if (channel === "auto" && !muxed && !force && !offset && video.audioTracks?.length > n) {
      for (let i = 0; i < video.audioTracks.length; i++)
        video.audioTracks[i].enabled = i === n;
      if (active) swap(null);
      return;
    }
    if (force && n === original) originalSilent = true;
    if (!force && !originalSilent && n === original && offset === originalOffset && channel === originalChannel) {
      if (active) swap(null);
      return;
    }
    if (active?.n === n && active.offset === offset && active.channel === channel) return;
    route();
    const item = spare?.n === n && spare.offset === offset && spare.channel === channel ? spare : create(n, offset, channel);
    if (item === spare) spare = null;
    return new Promise((resolve, reject) => {
      requested = Object.assign(item, {
        resolve,
        reject,
        deadline: performance.now() + 8500,
      });
      sync();
    });
  }
  listen("volumechange", volume);
  listen("play", sync);
  listen("waiting", () => {
    stalled = true;
    sync();
  });
  listen("playing", () => {
    stalled = false;
    sync();
  });
  listen("seeked", () => {
    stalled = false;
    sync();
  });
  for (const event of ["pause", "seeking", "ended", "ratechange"])
    listen(event, sync);
  const timer = setInterval(sync, 40);
  return {
    select,
    prefetch,
    destroy() {
      destroyed = true;
      clearInterval(timer);
      events.abort();
      requested?.reject();
      close(requested);
      close(active);
      close(spare);
      context?.close();
    },
  };
}
