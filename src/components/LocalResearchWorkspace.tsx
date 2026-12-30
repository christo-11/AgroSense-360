import { useCallback, useEffect, useState } from "react";
import type { FormEvent } from "react";
import { BookOpen, FileText, Mic, Search, Trash2, Upload, Volume2 } from "lucide-react";
import { api, type LocalResearchCitation, type LocalResearchDocument } from "../api";
import { useLanguage } from "../i18n/LanguageContext";
import { useVoiceAssistant } from "../hooks/useVoiceAssistant";

export default function LocalResearchWorkspace() {
  const { language, t } = useLanguage();
  const [documents, setDocuments] = useState<LocalResearchDocument[]>([]);
  const [documentCount, setDocumentCount] = useState(0);
  const [file, setFile] = useState<File | null>(null);
  const [documentSearch, setDocumentSearch] = useState("");
  const [query, setQuery] = useState("");
  const [answer, setAnswer] = useState("");
  const [citations, setCitations] = useState<LocalResearchCitation[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const voice = useVoiceAssistant();

  const refreshDocuments = useCallback(async (search = "") => {
    setError("");
    try {
      const response = await api.localResearchDocuments(search);
      setDocuments(response.items);
      setDocumentCount(response.total);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Saved local documents could not be loaded.");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { void refreshDocuments(); }, [refreshDocuments]);

  async function uploadDocument(event: FormEvent) {
    event.preventDefault();
    if (!file || busy) return;
    setBusy("upload");
    setError("");
    setSuccess("");
    try {
      const uploaded = await api.uploadLocalResearchDocument(file);
      setSuccess(`${uploaded.filename} · ${uploaded.page_count} ${t("page")}.`);
      setFile(null);
      await refreshDocuments(documentSearch);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Document upload failed.");
    } finally {
      setBusy("");
    }
  }

  async function searchDocuments(event: FormEvent) {
    event.preventDefault();
    setLoading(true);
    await refreshDocuments(documentSearch);
  }

  async function deleteDocument(document: LocalResearchDocument) {
    setBusy(document.id);
    setError("");
    setSuccess("");
    try {
      await api.deleteLocalResearchDocument(document.id);
      setSuccess(`${document.filename} · ${t("localDocuments")}.`);
      await refreshDocuments(documentSearch);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Document could not be deleted.");
    } finally {
      setBusy("");
    }
  }

  async function askResearch(event: FormEvent) {
    event.preventDefault();
    if (!query.trim() || busy) return;
    setBusy("search");
    setError("");
    setAnswer("");
    setCitations([]);
    try {
      const response = await api.askLocalResearch(query.trim(), 3, language);
      setAnswer(response.answer);
      setCitations(response.citations);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : t("researchSearchError"));
    } finally {
      setBusy("");
    }
  }

  return (
    <section className="research-workspace" aria-label={t("researchAssistant")}>
      <div className="research-disclaimer">
        <strong>{t("localResearchLibrary")}</strong> · {t("localResearchDescription")}
      </div>

      <div className="research-grid">
        <article className="research-panel glass-card">
          <div className="panel-heading">
            <div className="panel-heading-icon"><Upload size={16} /></div>
            <div><h2>{t("localDocuments")}</h2><p>{documentCount} {t("savedDocuments")}</p></div>
          </div>
          <form className="research-inline-form" onSubmit={uploadDocument}>
            <label className="research-file-label">
              <FileText size={15} />
              <span>{file?.name ?? t("chooseResearchFile")}</span>
              <input
                type="file"
                accept=".txt,.md,.pdf,text/plain,text/markdown,application/pdf"
                onChange={(event) => setFile(event.target.files?.[0] ?? null)}
                aria-label="Choose a local research document"
              />
            </label>
            <button className="button button-primary" type="submit" disabled={!file || busy === "upload"}>
              <Upload size={14} /> {busy === "upload" ? t("saving") : t("upload")}
            </button>
          </form>
          <form className="research-query-form" onSubmit={searchDocuments}>
            <label>
              <span className="sr-only">Filter saved documents by filename or text</span>
              <input
                value={documentSearch}
                onChange={(event) => setDocumentSearch(event.target.value)}
                placeholder={t("filterDocuments")}
              />
            </label>
            <button className="button button-secondary" type="submit"><Search size={14} /> {t("searchFiles")}</button>
          </form>
          {loading ? (
            <div className="research-empty" role="status">{t("loadingDocuments")}</div>
          ) : documents.length ? (
            <ul className="research-document-list">
              {documents.map((document) => (
                <li key={document.id}>
                  <FileText size={15} />
                  <span><strong>{document.filename}</strong><small>{document.page_count} page(s) · {(document.size_bytes / 1024).toFixed(1)} KB · {new Date(document.uploaded_at).toLocaleDateString()}</small></span>
                  <button
                    className="icon-button"
                    type="button"
                    aria-label={`Delete ${document.filename}`}
                    disabled={busy === document.id}
                    onClick={() => void deleteDocument(document)}
                  ><Trash2 size={14} /></button>
                </li>
              ))}
            </ul>
          ) : (
            <div className="research-empty"><BookOpen size={16} />{t("noDocumentsMatch")}</div>
          )}
        </article>

        <article className="research-panel glass-card">
          <div className="panel-heading">
            <div className="panel-heading-icon"><Search size={16} /></div>
            <div><h2>{t("askLocalLibrary")}</h2><p>{t("cropProfilesExcerpts")}</p></div>
          </div>
          <form className="research-query-form" onSubmit={askResearch}>
            <label>
              <span>{t("researchQuestion")}</span>
              <input
                value={query}
                onChange={(event) => setQuery(event.target.value)}
                placeholder={t("researchPlaceholder")}
                maxLength={1000}
              />
            </label>
            <button className="button button-primary" type="submit" disabled={busy === "search" || query.trim().length < 2}>
              <Search size={14} /> {busy === "search" ? t("searching") : t("ask")}
            </button>
          </form>
          {answer && (
            <div className="research-answer" aria-live="polite">
              <h3>{t("localAnswerTitle")}</h3>
              <p>{answer}</p>
              {citations.length > 0 && (
                <details className="research-citations">
                  <summary>{t("viewCitedSources", { count: citations.length })}</summary>
                  <ol className="local-research-citations">
                    {citations.map((citation, index) => (
                      <li key={`${citation.document_id ?? citation.source}-${citation.page}-${index}`}>
                        <strong>{citation.source} · {t("page")} {citation.page}</strong>
                        <p>{citation.excerpt}</p>
                      </li>
                    ))}
                  </ol>
                </details>
              )}
              <div className="voice-controls">
                <button className="button button-secondary" type="button" onClick={() => voice.listening ? voice.stopListening() : voice.startListening((transcript) => setQuery(transcript))}>
                  <Mic size={14} /> {voice.listening ? t("stopMicrophone") : t("microphone")}
                </button>
                <button className="button button-secondary" type="button" disabled={!answer && !voice.speaking} onClick={() => voice.speaking ? voice.stopSpeaking() : answer && voice.speak(answer)}>
                  <Volume2 size={14} /> {voice.speaking ? t("stop") : t("listen")}
                </button>
              </div>
              {(voice.voiceError || voice.speechNote) && <p className={voice.voiceError ? "voice-note voice-error" : "voice-note"} role={voice.voiceError ? "alert" : "status"}>{voice.voiceError || voice.speechNote}</p>}
            </div>
          )}
        </article>
      </div>

      {error && <p className="research-error" role="alert">{error}</p>}
      {success && <p className="research-success" role="status">{success}</p>}
    </section>
  );
}
