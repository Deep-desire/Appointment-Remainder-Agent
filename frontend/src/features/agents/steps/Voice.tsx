import { useEffect, useRef, useState } from "react";

import { api, unwrap, type AgentDraft } from "../../../api/client";
import { Field, Section, type StepProps } from "../components/fields";

const SPEEDS = { "en-IN": [0.7, 1.3], "hi-IN": [0.85, 1.15] } as const;
const MODELS = [
  ["gpt-4o-mini", "GPT-4o mini (fast)"],
  ["gpt-4.1-mini", "GPT-4.1 mini"],
  ["gpt-4.1", "GPT-4.1 (most capable)"],
] as const;

/** Plays one spoken sample. */
export function useSample() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const player = useRef<HTMLAudioElement>(undefined);
  useEffect(() => () => player.current?.pause(), []);

  async function play(voice: string, text = "") {
    setBusy(true);
    setError("");
    try {
      const audio = await unwrap<Blob>(
        api.POST("/agents/voice-sample", { body: { voice, text }, parseAs: "blob" }) as never,
      );
      player.current?.pause();
      player.current = new Audio(URL.createObjectURL(audio));
      await player.current.play();
    } catch (problem) {
      setError((problem as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return { play, busy, error };
}

export function Voice({ draft, set, data, canEdit }: StepProps) {
  const [word, setWord] = useState({ word: "", say: "" });
  const sample = useSample();
  const language = draft.language ?? "en-IN";
  const voices = data.voices[language] ?? [];
  const [slowest, fastest] = SPEEDS[language];
  const speed = draft.speed ?? 1;
  const said = draft.pronunciations ?? [];

  function speak(next: NonNullable<AgentDraft["language"]>) {
    const [low, high] = SPEEDS[next];
    set({
      language: next,
      voice: data.voices[next]?.[0]?.id,
      speed: Math.min(high, Math.max(low, speed)),
    });
  }

  return (
    <>
      <Section title="Voice, speed and language" hint="Deepgram Flux voices.">
        <div className="fg">
          <label>
            Language
            <select value={language} onChange={(e) => speak(e.target.value as typeof language)}>
              <option value="en-IN">English</option>
              <option value="hi-IN">Hindi</option>
            </select>
          </label>
          <label>
            Voice
            <select value={draft.voice} onChange={(e) => set({ voice: e.target.value })}>
              {voices.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.name} · {v.accent} · {v.style}
                </option>
              ))}
            </select>
          </label>
        </div>
        {canEdit && (
          <button
            type="button"
            className="btn"
            disabled={sample.busy}
            onClick={() => void sample.play(draft.voice ?? "")}
          >
            {sample.busy ? "Loading…" : "Preview voice"}
          </button>
        )}
        {sample.error && (
          <p className="err" role="alert">
            {sample.error}
          </p>
        )}
        <label>
          Speaking speed: {speed.toFixed(2)}x
          <input
            type="range"
            min={slowest}
            max={fastest}
            step={0.05}
            value={speed}
            onChange={(e) => set({ speed: Number(e.target.value) })}
          />
        </label>
        <p className="mute">
          The agent hears English and Hindi, also mixed. It speaks the language chosen here.
        </p>
      </Section>
      <Section title="Advanced AI model settings">
        <div className="fg">
          <label>
            Model
            <select
              value={draft.model}
              onChange={(e) => set({ model: e.target.value as AgentDraft["model"] })}
            >
              {MODELS.map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
          </label>
          <label>
            Creativity: {(draft.temperature ?? 0.4).toFixed(1)}
            <input
              type="range"
              min={0}
              max={1}
              step={0.1}
              value={draft.temperature ?? 0.4}
              onChange={(e) => set({ temperature: Number(e.target.value) })}
            />
          </label>
        </div>
      </Section>
      <Section title="Pronunciation" hint="Tell the agent how to say names and short forms.">
        <ul className="faq">
          {said.map((p, i) => (
            <li key={p.word + i} className="row">
              <span>
                <b>{p.word}</b> is said “{p.say}”
              </span>
              <button
                type="button"
                className="btn"
                onClick={() => set({ pronunciations: said.filter((_, j) => j !== i) })}
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
        <div className="row">
          <Field label="Word" value={word.word} onChange={(v) => setWord({ ...word, word: v })} />
          <Field
            label="Say it as"
            value={word.say}
            onChange={(v) => setWord({ ...word, say: v })}
          />
          <button
            type="button"
            className="btn"
            disabled={!word.word.trim() || !word.say.trim() || said.length >= 40}
            onClick={() => {
              set({ pronunciations: [...said, word] });
              setWord({ word: "", say: "" });
            }}
          >
            Add rule
          </button>
        </div>
      </Section>
    </>
  );
}
