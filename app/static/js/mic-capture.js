// Microphone capture shared by Rehearsal and the live console: getUserMedia → the pcm-capture AudioWorklet
// (a same-origin module, so the CSP's script-src 'self' covers it) → PCM16 little endian, 24 kHz mono, posted
// as ~100 ms ArrayBuffers (2,400 samples, 4,800 bytes). Audio is handed to `onChunk` only: never stored or logged.
export const WORKLET_URL = "/static/js/pcm-capture.js";

export class MicError extends Error {
  // kind: "unsupported" (no AudioWorklet/getUserMedia), "denied" (permission), "unavailable" (no device or busy),
  // "failed" (the audio graph could not start).
  constructor(kind) {
    super(kind);
    this.kind = kind;
  }
}

export function micSupported() {
  return Boolean(navigator.mediaDevices && window.AudioContext && window.AudioWorkletNode);
}

// Resolves to {setActive(on), close()}; close() stops every track, so the browser's microphone light goes off.
export async function openMic(onChunk) {
  if (!micSupported()) throw new MicError("unsupported");
  let stream;
  try {
    stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });
  } catch (e) {
    throw new MicError(e && (e.name === "NotAllowedError" || e.name === "SecurityError") ? "denied" : "unavailable");
  }
  let ctx = null;
  try {
    ctx = new AudioContext();
    await ctx.audioWorklet.addModule(WORKLET_URL);
    const source = ctx.createMediaStreamSource(stream);
    const node = new AudioWorkletNode(ctx, "pcm-capture", { numberOfInputs: 1, numberOfOutputs: 0, channelCount: 1 });
    node.port.onmessage = (e) => onChunk(e.data);
    source.connect(node);
    if (ctx.state === "suspended") await ctx.resume();
    let closed = false;
    return {
      setActive(on) {
        if (!closed) node.port.postMessage({ active: on });
      },
      close() {
        if (closed) return;
        closed = true;
        node.port.onmessage = null;
        source.disconnect();
        stream.getTracks().forEach((t) => t.stop());
        ctx.close().catch(() => {});
      },
    };
  } catch {
    stream.getTracks().forEach((t) => t.stop());
    if (ctx) ctx.close().catch(() => {});
    throw new MicError("failed");
  }
}
