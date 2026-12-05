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

  constructor({ onText, onStatus, onError, endpoint = () => "/api/transcribe" }) {
    this.onText = onText;
    this.onStatus = onStatus;
    this.onError = onError;
    this.endpoint = endpoint;
    this.status = "idle";
    this.microphoneActive = false;
    this.capture = null;
    this.startingStream = null;
    this.pending = Promise.resolve();
    this.epoch = 0;
    this.processing = 0;
    globalThis.addEventListener("pagehide", () => this.cancel());
  }

  report(next = this.status === "starting" && !this.capture
      ? "starting"
      : this.stopping ? "stopping"
      : this.processing ? "processing"
      : this.capture ? "listening" : "idle") {
    const microphoneActive = Boolean(this.capture || this.startingStream);
    if (this.status === next && this.microphoneActive === microphoneActive) return;
    this.status = next;
    this.microphoneActive = microphoneActive;
    this.onStatus({ state: next, microphoneActive });
  }

  async start(requestContext) {
    if (this.capture) return true;
    if (this.status !== "idle") return false;
    if (!VoiceSession.available()) {
      this.onError("This app window cannot access local audio.");
      return false;
    }

    const epoch = ++this.epoch;
    this.report("starting");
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
      this.startingStream = stream;
      this.report();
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
        if (data.done) capture.onDone?.(true);
        if (data.samples) {
          capture.receivedSpeech = true;
          this.enqueue(wav(data.samples, data.sampleRate), epoch, requestContext);
        }
      };
      processor.onprocessorerror = () => this.interrupted(capture);
      for (const track of stream.getAudioTracks()) {
        track.addEventListener("ended", () => this.interrupted(capture), { once: true });
      }
      source.connect(processor).connect(mute).connect(context.destination);
      await context.resume();
      if (epoch !== this.epoch) return false;
      if (stream.getAudioTracks().some(track => track.readyState === "ended")) throw Error("Microphone disconnected");
      this.capture = capture;
      this.report();
      return true;
    } catch (error) {
      if (epoch === this.epoch) {
        this.onError(error?.name === "NotAllowedError"
          ? "Microphone access was declined. Allow it in your microphone settings, or type your request."
          : "Could not start the microphone. Check your input device, or type your request.");
      }
      return false;
    } finally {
      if (this.startingContext === context) this.startingContext = null;
      if (this.startingStream === stream) this.startingStream = null;
      if (this.capture?.context !== context) {
        stream?.getTracks().forEach(track => track.stop());
        if (context && context.state !== "closed") await context.close().catch(() => {});
      }
      if (epoch === this.epoch && this.status === "starting") this.report("idle");
    }
  }

  interrupted(capture) {
    if (this.capture !== capture) return;
    capture.onDone?.();
    this.release();
    this.onError(this.processing
      ? "The microphone stopped. You can type while Fieldwork finishes transcribing."
      : "The microphone stopped. Choose Dictate to try again, or type your request.");
  }

  enqueue(audio, epoch, requestContext) {
    this.processing++;
    this.report();
    this.pending = this.pending.then(async () => {
      if (epoch !== this.epoch) return;
      this.request = new AbortController();
      const timeout = setTimeout(() => this.request?.abort(), 130000);
      try {
        const response = await fetch(this.endpoint(requestContext), {
          method: "POST",
          headers: { "Content-Type": audio.type },
          body: audio,
          signal: this.request.signal,
        });
        const result = await response.json().catch(() => null);
        if (epoch !== this.epoch) return;
        if (!response.ok || typeof result?.text !== "string") {
          this.onError(result?.error || "Could not transcribe the recording. Try dictating again or type your request.");
        } else if (result.text.trim()) {
          await this.onText(result.text, requestContext);
        }
      } catch (error) {
        if (epoch === this.epoch) this.onError(error.name === "AbortError"
          ? "Transcription timed out. Try a shorter recording or type your request."
          : "Could not transcribe the recording. Try dictating again or type your request.");
      } finally {
        clearTimeout(timeout);
        this.request = null;
      }
    }).finally(() => {
      this.processing--;
      this.report();
    });
  }

  stop({ reportEmpty = false } = {}) {
    if (this.stopping) return this.stopping;
    if (this.status === "starting") {
      this.epoch++;
      this.releaseStartingCapture();
      this.report("idle");
      return Promise.resolve();
    }
    this.stopping = this.finish(reportEmpty);
    this.report();
    return this.stopping;
  }

  async finish(reportEmpty) {
    const capture = this.capture;
    if (capture) {
      let timer;
      const completed = await new Promise((resolve) => {
        capture.onDone = resolve;
        timer = setTimeout(() => {
          this.onError("The microphone stopped before its last segment could be read.");
          resolve();
        }, 1500);
        capture.processor.port.postMessage("finish");
      });
      clearTimeout(timer);
      this.release();
      if (reportEmpty && completed && !capture.receivedSpeech) {
        this.onError("No speech was captured. Try dictating again or type your request.");
      }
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
    this.releaseStartingCapture();
    this.request?.abort();
    this.capture?.onDone?.();
    this.release();
    if (this.status === "starting") this.report("idle");
  }

  releaseStartingCapture() {
    const stream = this.startingStream;
    this.startingStream = null;
    stream?.getTracks().forEach(track => track.stop());
    const context = this.startingContext;
    this.startingContext = null;
    if (context && context.state !== "closed") void context.close().catch(() => {});
  }
}
