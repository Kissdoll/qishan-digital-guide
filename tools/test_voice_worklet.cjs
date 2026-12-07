// Verify real resampling counts, PCM bounds and RMS with synthetic audio.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.join(__dirname, '../assets/voice_worklet.js'), 'utf8');
for (const rate of [44100, 48000]) {
  let Capture;
  const packets = [];
  const sandbox = { sampleRate: rate, registerProcessor: (name, cls) => { Capture = cls; },
    AudioWorkletProcessor: class { constructor() { this.port = {postMessage: value => packets.push(value)}; } } };
  vm.runInNewContext(source, sandbox);
  const processor = new Capture();
  for (let offset = 0; offset < rate; offset += 128) {
    const input = Float32Array.from({length: Math.min(128, rate - offset)},
      (_, i) => .5 * Math.sin(2 * Math.PI * 440 * (offset + i) / rate));
    assert.equal(processor.process([[input]]), true);
  }
  assert.equal(packets.length, 10, rate + ' Hz must yield 16000 samples in one second');
  for (const packet of packets) {
    const samples = new Int16Array(packet.pcm);
    assert.equal(samples.length, 1600);
    assert.ok(packet.rms > .3 && packet.rms < .4);
    assert.ok(Math.max(...samples) <= 16384 && Math.min(...samples) >= -16384);
  }
}
console.log('Voice worklet: 44.1/48 kHz resampling, PCM and RMS passed.');
