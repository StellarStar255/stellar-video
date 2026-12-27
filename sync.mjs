// Use a fixed correction with hysteresis. Continuously changing playbackRate
// can itself disturb the audio clock on some browsers.
export function alignedRate(rate, diff, previous, managed = false) {
  // ManagedMediaSource can restart audio output on every rate adjustment.
  // That pause feeds back into the next drift measurement on iPhone.
  if (managed || rate <= 0) return rate;
  const adjusted = Math.max(0.25, Math.min(4, rate * (diff < 0 ? 1.04 : 0.96)));
  const threshold = previous === adjusted ? 0.006 : 0.014;
  return Math.abs(diff) > threshold ? adjusted : rate;
}

export function needsAudioSeek(item, video, diff, now, managed) {
  const drift = Math.abs(diff);
  const scale = Math.max(1, video.playbackRate);
  if (video.paused || drift <= 0.075 * scale) {
    item.driftSince = undefined;
    return video.paused && drift > 0.008;
  }
  if (managed) {
    // Let the decoder settle after a start or a rate change. Large jumps
    // (including scrubbing) still follow the video immediately.
    item.driftSince ??= now;
    if (drift < 0.25 * scale && now - item.driftSince < 350) return false;
  }
  if (now - item.lastSeek < (managed ? 1000 : 200) &&
      Math.abs(video.currentTime - item.target) < (managed ? 1.25 : 0.5) * scale)
    return false;
  item.driftSince = undefined;
  return true;
}
