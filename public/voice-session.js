const audioContext = () => globalThis.AudioContext || globalThis.webkitAudioContext;

function wav(samples, sampleRate) {
  const bytes = new ArrayBuffer(44 + samples.length * 2);
  const view = new DataView(bytes);
  const label = (offset, value) => {
    for (let i = 0; i < value.length; i++) view.setUint8(offset + i, value.charCodeAt(i));
  };
  label(0, "RIFF");
  view.setUint32(4, bytes.byteLength - 8, true);
  label(8, "WAVE");
  label(12, "fmt ");
  view.setUint32(16, 16, true);
  view.setUint16(20, 1, true); // PCM
  view.setUint16(22, 1, true); // Mono
  view.setUint32(24, sampleRate, true);
  view.setUint32(28, sampleRate * 2, true);
  view.setUint16(32, 2, true);
  view.setUint16(34, 16, true);
  label(36, "data");
  view.setUint32(40, samples.length * 2, true);
  for (let i = 0; i < samples.length; i++) {
    const sample = Math.max(-1, Math.min(1, samples[i]));
    view.setInt16(44 + i * 2, sample * (sample < 0 ? 32768 : 32767), true);
  }
  return new Blob([bytes], { type: "audio/wav" });
}

export class VoiceSession {
  static available() {
    return Boolean(
      globalThis.navigator?.mediaDevices?.getUserMedia &&
      audioContext() &&
      globalThis.AudioWorkletNode,
    );
  }

  constructor({ onText, onStatus, onError }) {
    this.onText = onText;
    this.onStatus = onStatus;
    this.onError = onError;
    this.status = "idle";
    this.capture = null;
    this.pending = Promise.resolve();
    this.epoch = 0;
    this.processing = 0;
    globalThis.addEventListener("pagehide", () => this.cancel());
  }

  report() {
    const next = this.status === "starting" && !this.capture
      ? "starting"
      : this.stopping ? "stopping"
      : this.processing ? "processing"
      : this.capture ? "listening" : "idle";
    if (this.status === next) return;
    this.status = next;
    this.onStatus(next);
  }

  async start() {
    if (this.capture) return true;
    if (this.status !== "idle") return false;
    if (!VoiceSession.available()) {
      this.onError("This app window cannot access local audio.");
      return false;
    }

    const epoch = ++this.epoch;
    this.status = "starting";
    this.onStatus("starting");
    let context;
    let stream;
    try {
      const Context = audioContext();
      context = new Context();
      this.startingContext = context;
      // Resume while the start button still carries a user gesture.
      void context.resume().catch(() => {});
      stream = await navigator.mediaDevices.getUserMedia({
        audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
      });
      if (epoch !== this.epoch) return false;
      await context.audioWorklet.addModule(new URL("./voice-processor.js", import.meta.url));
      if (epoch !== this.epoch) return false;
      const processor = new AudioWorkletNode(context, "fieldwork-voice", {
        outputChannelCount: [1],
        channelCount: 1,
        channelCountMode: "explicit",
      });
      const source = context.createMediaStreamSource(stream);
      const mute = context.createGain();
      mute.gain.value = 0;
      const capture = { context, stream, processor, source, mute };
      processor.port.onmessage = ({ data }) => {
        if (this.capture !== capture) return;
        if (data.done) capture.onDone?.();
        if (data.samples) this.enqueue(wav(data.samples, data.sampleRate), epoch);
      };
      processor.onprocessorerror = () => this.interrupted(capture);
      for (const track of stream.getAudioTracks()) {
        track.addEventListener("ended", () => this.interrupted(capture), { once: true });
      }
      source.connect(processor).connect(mute).connect(context.destination);
      await context.resume();
      if (epoch !== this.epoch) return false;
      this.capture = capture;
      this.report();
      return true;
    } catch (error) {
      if (epoch === this.epoch) {
        this.status = "idle";
        this.onStatus("idle");
        this.onError(error?.name === "NotAllowedError"
          ? "Microphone access was declined. You can keep typing in this session."
          : "Microphone capture failed. Check your input device and try again.");
      }
      return false;
    } finally {
      if (this.startingContext === context) this.startingContext = null;
      if (this.capture?.context !== context) {
        stream?.getTracks().forEach(track => track.stop());
        if (context && context.state !== "closed") await context.close().catch(() => {});
      }
    }
  }

  interrupted(capture) {
    if (this.capture !== capture) return;
    capture.onDone?.();
    this.release();
    this.onError("Microphone capture stopped. Choose Dictate to start listening again.");
  }

  enqueue(audio, epoch) {
    this.processing++;
    this.report();
    this.pending = this.pending.then(async () => {
      if (epoch !== this.epoch) return;
      this.request = new AbortController();
      const timeout = setTimeout(() => this.request?.abort(), 130000);
      try {
        const response = await fetch("/api/transcribe", {
          method: "POST",
          headers: { "Content-Type": audio.type },
          body: audio,
          signal: this.request.signal,
        });
        const result = await response.json();
        if (!response.ok) throw Error(result.error || "Local transcription failed.");
        if (result.text && epoch === this.epoch) await this.onText(result.text);
      } catch (error) {
        if (epoch === this.epoch) this.onError(error.name === "AbortError"
          ? "Local transcription timed out. Try a shorter request."
          : error.message);
      } finally {
        clearTimeout(timeout);
        this.request = null;
      }
    }).finally(() => {
      this.processing--;
      this.report();
    });
  }

  stop() {
    if (this.stopping) return this.stopping;
    if (this.status === "starting") {
      this.epoch++;
      this.closeStartingContext();
      this.status = "idle";
      this.onStatus("idle");
      return Promise.resolve();
    }
    this.stopping = this.finish();
    this.report();
    return this.stopping;
  }

  async finish() {
    const capture = this.capture;
    if (capture) {
      let timer;
      await new Promise((resolve) => {
        capture.onDone = resolve;
        timer = setTimeout(() => {
          this.onError("The microphone stopped before its last segment could be read.");
          resolve();
        }, 1500);
        capture.processor.port.postMessage("finish");
      });
      clearTimeout(timer);
      this.release();
    }
    await this.pending;
    this.stopping = null;
    this.report();
  }

  release() {
    const capture = this.capture;
    if (!capture) return;
    this.capture = null;
    capture.processor.port.close();
    capture.stream.getTracks().forEach(track => track.stop());
    void capture.context.close().catch(() => {});
    this.report();
  }

  cancel() {
    this.epoch++;
    this.closeStartingContext();
    this.request?.abort();
    this.capture?.onDone?.();
    this.release();
    if (this.status === "starting") {
      this.status = "idle";
      this.onStatus("idle");
    }
  }

  closeStartingContext() {
    const context = this.startingContext;
    this.startingContext = null;
    if (context && context.state !== "closed") void context.close().catch(() => {});
  }
}
