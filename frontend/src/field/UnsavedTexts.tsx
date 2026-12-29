import { useEffect, useState, useSyncExternalStore } from "react";
import { Link } from "react-router";
import { AlertTriangle } from "lucide-react";
import { useApiClient } from "../api/query";
import { RETRY_MS } from "../offline/store";
import { textDrafts } from "./workText";
import "./unsavedTexts.css";

// On every page: work texts that are still only on this device. What was
// left from the last time is sent when the app opens and tried again while
// it is open; what the server refuses is shown, so that no text is lost
// without the user knowing.
function UnsavedTexts({ userId }: { userId: string }) {
  const { request } = useApiClient();
  const [copied, setCopied] = useState("");
  useSyncExternalStore(textDrafts.subscribe, textDrafts.version);

  useEffect(() => {
    void textDrafts.flushAll(userId, request);
    const again = () => void textDrafts.flushAll(userId, request, true);
    const timer = window.setInterval(again, RETRY_MS);
    // The app is put away or closed: do not wait for the typing to pause.
    const away = () => {
      if (document.visibilityState === "hidden") void textDrafts.flushAll(userId, request, true);
    };
    // Only when the device could not store the text (private mode).
    const closing = (event: BeforeUnloadEvent) => {
      if (textDrafts.onlyInMemory()) event.preventDefault();
    };
    window.addEventListener("online", again);
    window.addEventListener("pagehide", again);
    document.addEventListener("visibilitychange", away);
    window.addEventListener("beforeunload", closing);
    return () => {
      window.clearInterval(timer);
      window.removeEventListener("online", again);
      window.removeEventListener("pagehide", again);
      document.removeEventListener("visibilitychange", away);
      window.removeEventListener("beforeunload", closing);
    };
  }, [userId, request]);

  const unsaved = textDrafts.unsaved(userId);
  if (unsaved.length === 0) return null;
  return (
    <aside className="unsaved-texts" role="alert" aria-label="Text som inte är sparad">
      {unsaved.map((draft) => (
        <div key={draft.jobId} className="unsaved-text">
          <strong>
            <AlertTriangle size={18} aria-hidden="true" /> Texten på order {draft.order} är inte sparad
          </strong>
          <p>{draft.error} Texten finns kvar på den här enheten.</p>
          <blockquote>{draft.text || "(tom text)"}</blockquote>
          <div className="unsaved-actions">
            <button
              type="button"
              className="button primary"
              onClick={() => void textDrafts.flush(userId, draft.jobId, request).catch(() => undefined)}
            >
              Försök igen
            </button>
            <button
              type="button"
              className="button secondary"
              onClick={() =>
                void navigator.clipboard?.writeText(draft.text).then(
                  () => setCopied(draft.jobId),
                  () => undefined,
                )
              }
            >
              {copied === draft.jobId ? "Kopierad" : "Kopiera texten"}
            </button>
            <Link className="button secondary" to={draft.path}>
              Öppna ordern
            </Link>
            <button type="button" className="button ghost" onClick={() => textDrafts.discard(userId, draft.jobId)}>
              Ta bort texten
            </button>
          </div>
        </div>
      ))}
    </aside>
  );
}

export default UnsavedTexts;
