// Talk to an agent from the browser: microphone up, the agent's voice back.
import { currentToken, socketUrl, type AgentDraft } from "../api/client";

const MIC_RATE = 16000;
const SPEAKER_RATE = 24000;
// Runs on the audio thread: collects 100 ms of microphone sound as 16-bit samples.
const CAPTURE = `
registerProcessor("capture", class extends AudioWorkletProcessor {
  constructor() { super(); this.buffer = new Int16Array(1600); this.length = 0; }
  process(inputs) {
    for (const sample of inputs[0][0] ?? []) {
      this.buffer[this.length++] = Math.max(-1, Math.min(1, sample)) * 0x7fff;
      if (this.length === this.buffer.length) {
        this.port.postMessage(this.buffer.slice().buffer);
        this.length = 0;
      }
    }
    return true;
  }
});`;

export type TestMessage =
  | { type: "text"; role: string; content: string }
  | { type: "action"; text: string }
  | { type: "error"; message: string }
  | { type: "end" };

export type VoiceTest = { stop: () => void; say: (text: string) => void };

/** Starts a test conversation. */
export async function startVoiceTest(options: {
  sector: string;
  agent: AgentDraft;
  onMessage: (message: TestMessage) => void;
  onStopped: () => void;
}): Promise<VoiceTest> {
  const mic = await navigator.mediaDevices
    .getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
    .catch(() => {
      throw new Error("The microphone could not be used. Allow it in your browser.");
    });
  const input = new AudioContext({ sampleRate: MIC_RATE });
  const output = new AudioContext({ sampleRate: SPEAKER_RATE });
  const module = URL.createObjectURL(new Blob([CAPTURE], { type: "text/javascript" }));
  await input.audioWorklet.addModule(module);
  URL.revokeObjectURL(module);
  const capture = new AudioWorkletNode(input, "capture");
  input.createMediaStreamSource(mic).connect(capture);

  const socket = new WebSocket(socketUrl("/agents/test"));
  socket.binaryType = "arraybuffer";
  const playing = new Set<AudioBufferSourceNode>();
  let next = 0;
  let stopped = false;

  const clear = () => {
    playing.forEach((source) => source.stop());
    playing.clear();
    next = 0;
  };
  const play = (data: ArrayBuffer) => {
    const samples = new Int16Array(data);
    const buffer = output.createBuffer(1, samples.length, SPEAKER_RATE);
    buffer.getChannelData(0).set(Float32Array.from(samples, (s) => s / 0x8000));
    const source = output.createBufferSource();
    source.buffer = buffer;
    source.connect(output.destination);
    source.onended = () => playing.delete(source);
    next = Math.max(next, output.currentTime);
    source.start(next);
    next += buffer.duration;
    playing.add(source);
  };
  const stop = () => {
    if (stopped) return;
    stopped = true;
    socket.close();
    clear();
    mic.getTracks().forEach((track) => track.stop());
    void input.close();
    void output.close();
    options.onStopped();
  };

  socket.onopen = async () => {
    socket.send(
      JSON.stringify({
        type: "start",
        token: await currentToken(),
        sector: options.sector,
        agent: options.agent,
      }),
    );
    capture.port.onmessage = (event: MessageEvent<ArrayBuffer>) => {
      if (socket.readyState === WebSocket.OPEN) socket.send(event.data);
    };
  };
  socket.onmessage = (event: MessageEvent<ArrayBuffer | string>) => {
    if (typeof event.data !== "string") return play(event.data);
    const message = JSON.parse(event.data) as TestMessage | { type: "clear" };
    if (message.type === "clear") return clear();
    options.onMessage(message);
    // Let the goodbye finish before the speaker is closed.
    if (message.type === "end")
      setTimeout(stop, Math.max(0, next - output.currentTime) * 1000 + 300);
    if (message.type === "error") stop();
  };
  socket.onerror = () => {
    options.onMessage({ type: "error", message: "The server cannot be reached." });
    stop();
  };
  const say = (text: string) => {
    if (socket.readyState === WebSocket.OPEN) socket.send(JSON.stringify({ type: "say", text }));
  };
  return { stop, say };
}
