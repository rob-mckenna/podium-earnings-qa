// AudioWorkletProcessor: mono mic input -> PCM16 at 24 kHz, posted in ~100 ms chunks.
// Runs on the audio thread, so it only copies, resamples (linear) and converts.
const TARGET_RATE = 24000;
const CHUNK_SAMPLES = 2400;

class PcmCapture extends AudioWorkletProcessor {
  constructor() {
    super();
    this.step = sampleRate / TARGET_RATE;
    this.pos = 0;
    this.out = new Int16Array(CHUNK_SAMPLES);
    this.n = 0;
    this.active = true;
    this.port.onmessage = (e) => {
      if (e.data && typeof e.data.active === "boolean") {
        this.active = e.data.active;
        if (!this.active) this.flush();
      }
    };
  }

  flush() {
    if (this.n > 0) {
      const chunk = this.out.slice(0, this.n);
      this.port.postMessage(chunk.buffer, [chunk.buffer]);
      this.n = 0;
    }
  }

  push(sample) {
    const s = Math.max(-1, Math.min(1, sample));
    this.out[this.n++] = s < 0 ? s * 0x8000 : s * 0x7fff;
    if (this.n === CHUNK_SAMPLES) this.flush();
  }

  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    if (!this.active) {
      this.pos = 0;
      return true;
    }
    // pos is the fractional read position within this block; the remainder carries into the next block.
    while (this.pos < ch.length) {
      const i = Math.floor(this.pos);
      const frac = this.pos - i;
      const a = ch[i];
      const b = i + 1 < ch.length ? ch[i + 1] : a;
      this.push(a + (b - a) * frac);
      this.pos += this.step;
    }
    this.pos -= ch.length;
    return true;
  }
}

registerProcessor("pcm-capture", PcmCapture);
