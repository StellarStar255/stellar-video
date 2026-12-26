// Use a fixed correction with hysteresis. Continuously changing playbackRate
// can itself disturb the audio clock on some browsers.
export function alignedRate(rate, diff, previous) {
  if (rate <= 0) return rate;
  const adjusted = Math.max(0.25, Math.min(4, rate * (diff < 0 ? 1.04 : 0.96)));
  const threshold = previous === adjusted ? 0.006 : 0.014;
  return Math.abs(diff) > threshold ? adjusted : rate;
}
