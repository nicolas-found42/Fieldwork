import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import vm from "node:vm";

const code = readFileSync(new URL("../public/voice-processor.js", import.meta.url), "utf8");

function microphone() {
  const messages = [];
  const sampleRate = 48000;
  let processor;
  const sandbox = {
    sampleRate,
    AudioWorkletProcessor: class {
      port = { postMessage: (message) => messages.push(message) };
    },
    registerProcessor: (name, Worklet) => { processor = new Worklet(); },
  };
  vm.runInNewContext(code, sandbox);
  let phase = 0;

  function record(seconds, amplitude, rumble = 0) {
    const block = new Float32Array(128);
    const frameCount = Math.round(seconds * sampleRate / block.length);
    for (let frame = 0; frame < frameCount; frame++) {
      for (let i = 0; i < block.length; i++) {
        const time = phase++ * 2 * Math.PI / sampleRate;
        block[i] = amplitude * Math.sin(time * 210) + rumble * Math.sin(time * 49);
      }
      assert.equal(processor.process([[block]]), true);
    }
  }

  return { messages, processor, record, sampleRate };
}

test("continuous listening waits through silence and emits separate utterances", () => {
  const { messages, processor, record, sampleRate } = microphone();
  record(2, 0.003);
  record(0.4, 0.08);
  record(66, 0.003);
  assert.equal(messages.length, 1);
  assert.ok(messages[0].samples.length / sampleRate > 0.6, "capture includes pre-roll");
  assert.ok(messages[0].samples.length / sampleRate < 1, "silence is trimmed");
  record(0.4, 0.08);
  processor.port.onmessage({ data: "finish" });
  assert.equal(messages.length, 3, "end flushes the last utterance immediately");
  assert.equal(messages[1].sampleRate, sampleRate);
  assert.equal(messages[2].done, true);
  assert.equal(processor.process([]), false, "stopped processors no longer consume audio");
});

test("steady noise and a brief impulse never create a transcript", () => {
  const { messages, processor, record } = microphone();
  record(2, 0.006);
  record(0.02, 0.7);
  record(1, 0.006);
  processor.port.onmessage({ data: "finish" });
  assert.equal(messages.length, 1);
  assert.equal(messages[0].done, true);
});

test("loud cabin rumble does not open the speech gate or bury a request", () => {
  const { messages, processor, record, sampleRate } = microphone();
  record(4, 0, 0.09);
  assert.equal(messages.length, 0);
  record(0.4, 0.08, 0.09);
  record(3, 0, 0.09);
  assert.equal(messages.length, 1);
  assert.ok(messages[0].samples.length / sampleRate < 1);
  processor.port.onmessage({ data: "finish" });
  assert.equal(messages.length, 2);
  assert.equal(messages[1].done, true);
});

test("a long utterance is bounded without terminating the session", () => {
  const { messages, processor, record, sampleRate } = microphone();
  record(25, 0.08);
  processor.port.onmessage({ data: "finish" });
  assert.equal(messages.length, 3);
  assert.equal(messages[0].samples.length, sampleRate * 20);
  assert.ok(messages[1].samples.length / sampleRate > 4.9);
  assert.equal(messages[2].done, true);
});
