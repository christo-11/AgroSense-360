import { useCallback, useEffect, useRef, useState } from "react";
import type { Language } from "../i18n/translations";
import { useLanguage } from "../i18n/LanguageContext";

type SpeechRecognitionResult = ArrayLike<{ transcript: string }>;
type SpeechRecognitionEventLike = {
  resultIndex: number;
  results: ArrayLike<SpeechRecognitionResult>;
};
type SpeechRecognitionErrorLike = { error: string };
type SpeechRecognitionLike = {
  lang: string;
  interimResults: boolean;
  maxAlternatives: number;
  onresult: ((event: SpeechRecognitionEventLike) => void) | null;
  onerror: ((event: SpeechRecognitionErrorLike) => void) | null;
  onend: (() => void) | null;
  start: () => void;
  stop: () => void;
  abort: () => void;
};
type SpeechRecognitionConstructor = new () => SpeechRecognitionLike;
type SpeechWindow = Window & {
  SpeechRecognition?: SpeechRecognitionConstructor;
  webkitSpeechRecognition?: SpeechRecognitionConstructor;
};

export function useVoiceAssistant(languageOverride?: Language) {
  const { language: appLanguage, t } = useLanguage();
  const language = languageOverride ?? appLanguage;
  const recognitionRef = useRef<SpeechRecognitionLike | null>(null);
  const [listening, setListening] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [voiceError, setVoiceError] = useState("");
  const [speechNote, setSpeechNote] = useState("");

  const stopListening = useCallback(() => {
    recognitionRef.current?.stop();
    recognitionRef.current = null;
    setListening(false);
  }, []);

  const startListening = useCallback((onTranscript: (transcript: string) => void) => {
    setVoiceError("");
    setSpeechNote("");
    if (typeof window === "undefined") {
      setVoiceError(t("voiceMicUnsupported"));
      return;
    }
    const speechWindow = window as SpeechWindow;
    const Recognition = speechWindow.SpeechRecognition ?? speechWindow.webkitSpeechRecognition;
    if (!Recognition) {
      setVoiceError(t("voiceMicUnsupported"));
      return;
    }
    recognitionRef.current?.abort();
    const recognition = new Recognition();
    recognition.lang = language === "ml" ? "ml-IN" : "en-IN";
    recognition.interimResults = false;
    recognition.maxAlternatives = 1;
    recognition.onresult = (event) => {
      const transcript = event.results[event.resultIndex]?.[0]?.transcript?.trim();
      if (transcript) onTranscript(transcript);
    };
    recognition.onerror = (event) => {
      setListening(false);
      setVoiceError(
        event.error === "not-allowed" || event.error === "service-not-allowed"
          ? t("voicePermissionDenied")
          : t("voiceMicError"),
      );
    };
    recognition.onend = () => {
      recognitionRef.current = null;
      setListening(false);
    };
    recognitionRef.current = recognition;
    setListening(true);
    try {
      recognition.start();
    } catch {
      recognitionRef.current = null;
      setListening(false);
      setVoiceError(t("voiceMicError"));
    }
  }, [language, t]);

  const stopSpeaking = useCallback(() => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
    setSpeaking(false);
  }, []);

  const speak = useCallback((text: string) => {
    setVoiceError("");
    setSpeechNote("");
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      setVoiceError(t("voiceSpeechUnsupported"));
      return;
    }
    const synthesis = window.speechSynthesis;
    const voices = synthesis.getVoices();
    const voice = language === "ml"
      ? voices.find((candidate) => /^ml(-|$)/i.test(candidate.lang))
      : voices.find((candidate) => /^en-IN$/i.test(candidate.lang))
        ?? voices.find((candidate) => /^en(-|$)/i.test(candidate.lang));
    if (language === "ml" && !voice) {
      setSpeechNote(t("voiceMalayalamUnavailable"));
      return;
    }
    const utterance = new SpeechSynthesisUtterance(text);
    utterance.lang = voice?.lang ?? (language === "ml" ? "ml-IN" : "en-IN");
    if (voice) utterance.voice = voice;
    utterance.onend = () => setSpeaking(false);
    utterance.onerror = () => {
      setSpeaking(false);
      setVoiceError(t("voiceReadAloudError"));
    };
    synthesis.cancel();
    synthesis.speak(utterance);
    setSpeaking(true);
  }, [language, t]);

  useEffect(() => () => {
    recognitionRef.current?.abort();
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      window.speechSynthesis.cancel();
    }
  }, []);

  return {
    listening,
    speaking,
    voiceError,
    speechNote,
    startListening,
    stopListening,
    speak,
    stopSpeaking,
  };
}
