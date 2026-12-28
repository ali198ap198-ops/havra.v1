import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { Link, useParams } from "react-router";
import { ChevronLeft, Send, Users } from "lucide-react";
import { useApiClient, useApiQuery } from "../api/query";
import { PATHS } from "../app/navigation";
import { workshopErrorMessage } from "../shared/messages";
import { personName } from "../shared/utils";
import { EVERYONE, MESSAGE_MAX, messageTime, preview, threadName, threadRole, type StaffMessage, type StaffThread } from "./staffMessages";
import { useMessagePolling } from "./useMessagePolling";
import "./messages.css";

const THREADS = "/workshop/staff-messages";

// Meddelanden: one thread for the whole workshop and one per colleague. On a
// computer the list stands beside the open thread; on a phone one at a time.
function MessagesPage() {
  const selected = useParams().thread ?? null;
  const threads = useApiQuery<StaffThread[]>(THREADS);
  useMessagePolling(threads.reload);
  const list = threads.data ?? [];
  const open = list.find((thread) => thread.key === selected) ?? null;

  return (
    <div className={`messages-page${selected ? " has-thread" : ""}`}>
      <aside className="messages-list" aria-label="Konversationer">
        <h1>Meddelanden</h1>
        {threads.error !== null && threads.data === undefined && (
          <p className="job-error">{workshopErrorMessage(threads.error, "Kunde inte hämta meddelandena.")}</p>
        )}
        {threads.loading && threads.data === undefined && <p className="job-note">Hämtar...</p>}
        <ul>
          {list.map((thread) => (
            <li key={thread.key}>
              <Link
                to={`${PATHS.messages}/${thread.key}`}
                className={thread.unread > 0 ? "unread" : undefined}
                aria-current={thread.key === selected ? "page" : undefined}
              >
                <Avatar thread={thread} />
                <span className="messages-who">
                  <strong>{threadName(thread)}</strong>
                  <small>{preview(thread) || threadRole(thread) || (thread.key === EVERYONE ? "Skriv till hela verkstaden" : "")}</small>
                </span>
                <span className="messages-meta">
                  {thread.last && <time dateTime={thread.last.created_at}>{messageTime(thread.last.created_at)}</time>}
                  {thread.unread > 0 && (
                    <span className="nav-badge" aria-label={`${thread.unread} olästa`}>
                      {thread.unread}
                    </span>
                  )}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      </aside>
      {open ? (
        <Thread key={open.key} thread={open} onChanged={threads.reload} />
      ) : (
        <div className="messages-empty">
          <p>{selected && threads.data ? "Konversationen hittades inte." : "Välj vem du vill skriva till."}</p>
        </div>
      )}
    </div>
  );
}

function Avatar({ thread }: { thread: StaffThread }) {
  return (
    <span className="messages-avatar" aria-hidden="true">
      {thread.email ? personName(thread.email).slice(0, 1).toUpperCase() : <Users size={18} />}
    </span>
  );
}

function Thread({ thread, onChanged }: { thread: StaffThread; onChanged: () => void }) {
  const client = useApiClient();
  const path = `${THREADS}/${thread.key}`;
  const messages = useApiQuery<StaffMessage[]>(path);
  useMessagePolling(messages.reload);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  const [error, setError] = useState("");
  const end = useRef<HTMLDivElement>(null);
  const latest = messages.data?.at(-1);

  // What is shown is read: the server moves the mark to the last message.
  const read = useRef<string | null>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
    if (!latest || read.current === latest.id || document.visibilityState !== "visible") return;
    read.current = latest.id;
    client
      .request(`${path}/read`, { method: "POST", body: JSON.stringify({ up_to: latest.created_at }) })
      .then(onChanged)
      .catch(() => {
        // Marked again when the thread is fetched next time.
        read.current = null;
      });
  }, [client, path, latest, onChanged]);

  async function send() {
    const written = text.trim();
    if (!written || sending) return;
    setSending(true);
    setError("");
    try {
      await client.request(path, { method: "POST", body: JSON.stringify({ text: written }) });
      setText("");
      messages.reload();
      onChanged();
    } catch (err) {
      setError(workshopErrorMessage(err, "Meddelandet skickades inte. Försök igen."));
    } finally {
      setSending(false);
    }
  }

  // Enter sends and Shift+Enter makes a new line, on a computer.
  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    if (window.matchMedia("(pointer: coarse)").matches) return;
    event.preventDefault();
    void send();
  }

  return (
    <section className="messages-thread" aria-label={threadName(thread)}>
      <header>
        <Link to={PATHS.messages} className="icon-button messages-back" aria-label="Alla konversationer">
          <ChevronLeft size={20} />
        </Link>
        <Avatar thread={thread} />
        <div>
          <h2>{threadName(thread)}</h2>
          <small>{thread.key === EVERYONE ? "Alla utom läsare ser det du skriver här." : threadRole(thread)}</small>
        </div>
      </header>
      <div className="messages-log" role="log" aria-live="polite">
        {messages.data?.length === 0 && <p className="messages-none">Inga meddelanden än. Skriv det första.</p>}
        {messages.error !== null && messages.data === undefined && (
          <p className="job-error">{workshopErrorMessage(messages.error, "Kunde inte hämta meddelandena.")}</p>
        )}
        {messages.data?.map((message) => (
          <div key={message.id} className={`message${message.mine ? " mine" : ""}`}>
            {!message.mine && thread.key === EVERYONE && <strong>{message.sender ? personName(message.sender) : "Okänd"}</strong>}
            <p>{message.text}</p>
            <time dateTime={message.created_at}>{messageTime(message.created_at)}</time>
          </div>
        ))}
        <div ref={end} />
      </div>
      {error && (
        <p className="job-error" role="alert">
          {error}
        </p>
      )}
      {thread.active ? (
        <form
          className="messages-write"
          onSubmit={(event: FormEvent) => {
            event.preventDefault();
            void send();
          }}
        >
          <textarea
            rows={1}
            value={text}
            maxLength={MESSAGE_MAX}
            placeholder="Skriv ett meddelande"
            aria-label="Meddelande"
            onChange={(event) => setText(event.target.value)}
            onKeyDown={onKeyDown}
          />
          <button type="submit" className="button primary" disabled={sending || !text.trim()} aria-label="Skicka">
            <Send size={18} aria-hidden="true" /> <span>Skicka</span>
          </button>
        </form>
      ) : (
        <p className="job-note">Kontot är avstängt och kan inte ta emot meddelanden.</p>
      )}
    </section>
  );
}

export default MessagesPage;
