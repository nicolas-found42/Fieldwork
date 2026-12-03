// Keep short self-contained utterances and discard silence at the microphone.
class VoiceProcessor extends AudioWorkletProcessor {
  constructor() {
    super();
    this.block = new Float32Array(Math.round(sampleRate * 0.02));
    this.offset = 0;
    this.preRoll = [];
    this.blocks = [];
    this.noise = 0.003;
    this.voiced = 0;
    this.quiet = 0;
    this.closed = false;
    this.port.onmessage = ({ data }) => {
      if (data !== "finish") return;
      this.closed = true;
      if (this.offset) this.accept(this.block.slice(0, this.offset));
      this.flush();
      this.port.postMessage({ done: true });
    };
  }

  process(inputs) {
    if (this.closed) return false;
    const samples = inputs[0]?.[0];
    if (!samples) return true;
    for (const sample of samples) {
      this.block[this.offset++] = sample;
      if (this.offset === this.block.length) {
        this.accept(this.block);
        this.block = new Float32Array(this.block.length);
        this.offset = 0;
      }
    }
    return true;
  }

  accept(block) {
    let power = 0;
    for (const sample of block) power += sample * sample;
    const level = Math.sqrt(power / block.length);
    const speech = level >= Math.max(0.008, 3 * this.noise);
    if (!this.blocks.length && !speech) {
      this.noise = 0.95 * this.noise + 0.05 * level;
      this.preRoll.push(block);
      if (this.preRoll.length > 15) this.preRoll.shift();
      return;
    }
    if (!this.blocks.length) {
      this.blocks = this.preRoll;
      this.preRoll = [];
    }
    this.blocks.push(block);
    this.voiced += Number(speech);
    this.quiet = speech ? 0 : this.quiet + 1;
    if (this.quiet >= 40 || this.blocks.length >= 1000) this.flush();
  }

  flush() {
    if (this.voiced >= 8) {
      const kept = this.blocks.slice(0, this.blocks.length - Math.max(0, this.quiet - 6));
      const count = kept.reduce((sum, block) => sum + block.length, 0);
      const samples = new Float32Array(count);
      let offset = 0;
      for (const block of kept) {
        samples.set(block, offset);
        offset += block.length;
      }
      this.port.postMessage({ samples, sampleRate }, [samples.buffer]);
    }
    this.blocks = [];
    this.voiced = 0;
    this.quiet = 0;
  }
}

registerProcessor("fieldwork-voice", VoiceProcessor);
