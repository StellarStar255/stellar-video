import { strict as assert } from "node:assert";
import { alignedRate } from "./sync.mjs";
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
