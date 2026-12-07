/* Microphone input: downsample to 16 kHz and emit 100 ms PCM16 packets. */
class GuideVoiceCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.phase = 0;
    this.sum = 0;
    this.count = 0;
    this.samples = [];
    this.energy = 0;
  }
  process(inputs) {
    const channel = inputs[0] && inputs[0][0];
    if (!channel) return true;
    for (const sample of channel) {
      this.sum += sample;
      this.count++;
      this.phase += 16000;
      if (this.phase < sampleRate) continue;
      this.phase -= sampleRate;
      const value = Math.max(-1, Math.min(1, this.sum / this.count));
      this.samples.push(Math.round(value * (value < 0 ? 32768 : 32767)));
      this.energy += value * value;
      this.sum = 0;
      this.count = 0;
      if (this.samples.length === 1600) {
        const pcm = new Int16Array(this.samples);
        this.port.postMessage({pcm: pcm.buffer, rms: Math.sqrt(this.energy / 1600)}, [pcm.buffer]);
        this.samples = [];
        this.energy = 0;
      }
    }
    return true;
  }
}
registerProcessor('guide-voice-capture', GuideVoiceCapture);
