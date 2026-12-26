import Hls from "hls.js";

// The existing video stays the clock, including while its source is HLS.
// Route its original sound through a gain node so the player's mute button
// and volume slider keep their normal meaning when a second track is active.
export function soundRouter(video, playlist, original, onFailure) {
  let context,
    gain,
    active,
    spare,
    requested,
    destroyed = false,
    stalled = false,
    originalSilent = false;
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
  function create(n) {
    const el = document.createElement("audio");
    el.hidden = true;
    el.muted = true;
    el.preload = "auto";
    document.body.append(el);
    const item = { el, n };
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
      player.loadSource(playlist(n));
      player.attachMedia(el);
    } else el.src = playlist(n);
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
    if (video.audioTracks?.length > n) return;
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
    const item = requested || active;
    if (!item) return;
    const el = item.el;
    if (requested && performance.now() > item.deadline) {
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
    if (Math.abs(diff) > (video.paused ? 0.015 : 0.1 * Math.max(1, rate))) {
      el.currentTime = video.currentTime;
      return;
    }
    const desired =
      Math.abs(diff) > 0.035
        ? Math.max(0.25, Math.min(4, rate - diff * 0.45))
        : rate;
    if (Math.abs(el.playbackRate - desired) > 0.004) el.playbackRate = desired;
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
      requested &&
      el.readyState >= 2 &&
      (video.paused || (!el.paused && el.readyState >= 3))
    ) {
      requested = null;
      swap(item);
      item.resolve();
    }
  }
  async function select(n, force = false) {
    if (destroyed || requested) throw Error();
    if (!force && video.audioTracks?.length > n) {
      for (let i = 0; i < video.audioTracks.length; i++)
        video.audioTracks[i].enabled = i === n;
      if (active) swap(null);
      return;
    }
    if (force && n === original) originalSilent = true;
    if (!force && !originalSilent && n === original) {
      if (active) swap(null);
      return;
    }
    if (active?.n === n) return;
    route();
    const item = spare?.n === n ? spare : create(n);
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
  const timer = setInterval(sync, 65);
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
