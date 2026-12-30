import { useState } from "react";
import type { FormEvent } from "react";
import { ArrowUp, Mic, Sparkles, Volume2 } from "lucide-react";
import { api } from "../api";
import { useLanguage } from "../i18n/LanguageContext";
import { useVoiceAssistant } from "../hooks/useVoiceAssistant";

type CopilotMessage = {
  id: number;
  role: "farmer" | "copilot";
  text: string;
  sources?: string[];
};

const QUICK_PROMPTS = [
  "How to grow Black Pepper?",
  "Best crops for Ernakulam?",
  "Check my plot health",
  "Today's market rates",
];
const QUICK_PROMPT_KEYS = [
  "quickBlackPepper",
  "quickDistrictCrops",
  "quickPlotHealth",
  "quickMarketRates",
] as const;

export default function LocalCopilotWorkspace() {
  const { language, t } = useLanguage();
  const [question, setQuestion] = useState("");
  const [messages, setMessages] = useState<CopilotMessage[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const voice = useVoiceAssistant();
  const latestAnswer = [...messages].reverse().find((message) => message.role === "copilot")?.text;

  async function ask(rawQuestion: string) {
    const trimmed = rawQuestion.trim();
    if (!trimmed || busy) return;
    setQuestion("");
    setError("");
    setBusy(true);
    setMessages((current) => [...current, { id: Date.now(), role: "farmer", text: trimmed }]);
    try {
      const response = await api.askLocalCopilot(trimmed, undefined, language);
      setMessages((current) => [
        ...current,
        {
          id: Date.now() + 1,
          role: "copilot",
          text: response.answer,
          sources: response.sources,
        },
      ]);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("copilotError"));
    } finally {
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void ask(question);
  }

  return (
    <section className="local-copilot-workspace" aria-label={t("aiCopilot")}>
      <div className="local-copilot-intro glass-card">
        <div className="local-copilot-icon"><Sparkles size={19} /></div>
        <div>
          <strong>{t("copilotIntro")}</strong>
          <p>{t("copilotSourcesIntro")}</p>
        </div>
        <span className="local-copilot-badge">LOCAL SQLITE</span>
      </div>

      <div className="local-copilot-chat glass-card" aria-live="polite">
        {messages.length === 0 ? (
          <div className="local-copilot-empty">
            <Sparkles size={23} />
            <strong>{t("whatFarmQuestion")}</strong>
            <span>{t("copilotAnswerNote")}</span>
          </div>
        ) : (
          <ol className="local-copilot-messages">
            {messages.map((message) => (
              <li key={message.id} className={`local-copilot-message ${message.role}`}>
                <span className="local-copilot-speaker">{message.role === "farmer" ? t("you") : t("localAnswer")}</span>
                <p>{message.text}</p>
                {message.sources && (
                  <div className="local-copilot-sources">
                    <strong>{t("sources")}</strong>
                    <ul>{message.sources.map((source) => <li key={source}>{source}</li>)}</ul>
                  </div>
                )}
              </li>
            ))}
          </ol>
        )}
        {busy && <div className="local-copilot-loading" role="status">{t("copilotLoading")}</div>}
      </div>

      <div className="local-copilot-quick-prompts" aria-label={t("searchPrompt")}>
        {QUICK_PROMPTS.map((prompt, index) => (
          <button key={prompt} className="button button-secondary" type="button" disabled={busy} onClick={() => void ask(prompt)}>
            {t(QUICK_PROMPT_KEYS[index])}
          </button>
        ))}
      </div>

      <div className="voice-controls">
        <button className="button button-secondary" type="button" onClick={() => voice.listening ? voice.stopListening() : voice.startListening((transcript) => setQuestion(transcript))}>
          <Mic size={14} /> {voice.listening ? t("stopMicrophone") : t("microphone")}
        </button>
        <button className="button button-secondary" type="button" disabled={!latestAnswer && !voice.speaking} onClick={() => voice.speaking ? voice.stopSpeaking() : latestAnswer && voice.speak(latestAnswer)}>
          <Volume2 size={14} /> {voice.speaking ? t("stop") : t("listen")}
        </button>
      </div>
      {(voice.voiceError || voice.speechNote) && <p className={voice.voiceError ? "voice-note voice-error" : "voice-note"} role={voice.voiceError ? "alert" : "status"}>{voice.voiceError || voice.speechNote}</p>}
      {error && <p className="research-error" role="alert">{error}</p>}
      <form className="local-copilot-form glass-card" onSubmit={submit}>
        <label className="sr-only" htmlFor="local-copilot-question">{t("copilotAskLabel")}</label>
        <input
          id="local-copilot-question"
          value={question}
          onChange={(event) => setQuestion(event.target.value)}
          placeholder={t("copilotPlaceholder")}
          maxLength={1000}
          disabled={busy}
        />
        <button className="button button-primary" type="submit" disabled={busy || question.trim().length < 2}>
          <ArrowUp size={16} /> {t("send")}
        </button>
      </form>
      <p className="research-muted">{t("localGuidanceNote")}</p>
    </section>
  );
}
