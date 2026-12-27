import { strict as assert } from "node:assert";
import { alignedRate, needsAudioSeek } from "./sync.mjs";
for (const speed of [0.5, 1, 1.5, 2]) {
  for (const initial of [-0.068, -0.031, 0.031, 0.068]) {
    let diff = initial, rate = speed;
    for (let i = 0; i < 100; ++i) {
      rate = alignedRate(speed, diff, rate);
      assert.ok(Math.abs(rate / speed - 1) <= 0.041);
      diff += (rate - speed) * 0.04;
    }
    assert.ok(Math.abs(diff) < 0.007);
    assert.equal(rate, speed);
  }
  assert.equal(alignedRate(speed, 0.012, speed), speed);
  assert.equal(alignedRate(speed, 0.012, speed * 0.96), speed * 0.96);
}

// Managed media can lose a decoder buffer each time playbackRate changes.
for (const speed of [0.5, 1, 1.5, 2]) {
  const video = { playbackRate: speed, currentTime: 15, paused: false };
  const item = {};
  for (let ms = 0; ms < 60000; ms += 40) {
    const diff = ms % 12000 < 240 ? -0.11 : -0.035;
    assert.equal(alignedRate(speed, diff, speed, true), speed);
    assert.equal(needsAudioSeek(item, video, diff, ms, true), false);
  }
  assert.equal(needsAudioSeek(item, video, -0.11 * speed * 2, 60000, true), false);
  assert.equal(needsAudioSeek(item, video, -0.11 * speed * 2, 60400, true), true);
  item.lastSeek = 60400;
  item.target = video.currentTime;
  assert.equal(needsAudioSeek(item, video, 0.7, 60500, true), false);
  video.currentTime = 50;
  assert.equal(needsAudioSeek(item, video, -35, 60500, true), true);
  video.paused = true;
  assert.equal(needsAudioSeek(item, video, 0.02, 60500, true), true);
}
