import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { ChevronLeft, ListChecks } from "lucide-react";
import { useApiClient, useApiQuery } from "../api/query";
import { locationPath, partPath } from "../app/navigation";
import { formatMoney } from "../shared/jobLogic";
import { workshopErrorMessage } from "../shared/messages";
import { formatQuantity } from "../shared/quantities";
import { can, type UserRole } from "../shared/roles";
import { formatDateTime } from "../shared/utils";
import { COUNT_REASON_LABELS } from "../warehouse/stockCounts";
import {
  CONFIDENCE_LABELS,
  DECISION_LABELS,
  DEVIATION_STATUS_LABELS,
  EVENT_LABELS,
  SEVERITY_LABELS,
  eventText,
  isActive,
  mayHandle,
  sourcePath,
  type DeviationDetail,
  type DeviationStatus,
} from "./deviations";
import MaterialActions, { type Act } from "./MaterialActions";

type Props = { id: string; role: UserRole; onClose: () => void };

// One deviation: what was found and from what, why it matters, what to do,
// and everything that has happened to it.
function DeviationView({ id, role, onClose }: Props) {
  const { request } = useApiClient();
  const path = `/workshop/deviations/${id}`;
  const query = useApiQuery<DeviationDetail>(path);
  const [comment, setComment] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  const act: Act = async (run, fallback, success = "") => {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await run();
      setNotice(success);
      return true;
    } catch (err) {
      setError(workshopErrorMessage(err, fallback));
      return false;
    } finally {
      setBusy(false);
    }
  };
  const send = (url: string, method: "POST" | "PATCH", body: unknown, success?: string) =>
    act(() => request(url, { method, body: JSON.stringify(body) }), "Kunde inte spara ändringen.", success);

  const back = (
    <button type="button" className="button ghost deviation-back" onClick={onClose}>
      <ChevronLeft size={18} aria-hidden="true" /> Alla avvikelser
    </button>
  );
  const one = query.data;
  if (!one) {
    return (
      <section className="job-card">
        {back}
        <p className={query.error ? "job-error" : "job-note"}>
          {query.error ? workshopErrorMessage(query.error, "Kunde inte hämta avvikelsen.") : "Hämtar..."}
        </p>
      </section>
    );
  }

  const active = isActive(one.status);
  const handles = mayHandle(role, one.group);
  // Settled with what is written, so a decision always can say why.
  const setStatus = (status: DeviationStatus, success: string) =>
    void send(`${path}/status`, "POST", { status, comment: comment.trim() || null }, success).then((sent) => {
      if (sent) setComment("");
    });
  const sources = one.sources.filter((source) => source.id !== one.part_id && source.id !== one.work_order_id);

  return (
    <section className="job-card deviation-view" aria-labelledby="deviation-title">
      {back}
      <div className="deviation-tags">
        <span className={`severity ${one.severity}`}>{SEVERITY_LABELS[one.severity]}</span>
        <span className="job-muted">
          {DEVIATION_STATUS_LABELS[one.status]}
          {one.decision ? ` · ${DECISION_LABELS[one.decision]}` : ""}
        </span>
      </div>
      <h2 id="deviation-title">{one.title}</h2>
      <p>{one.description}</p>
      {one.cleared_at && active && <p className="job-note ok">Stämmer sedan {formatDateTime(one.cleared_at)}. Du kan avsluta den.</p>}

      <dl className="deviation-facts">
        {one.part_id && (
          <>
            <dt>Artikel</dt>
            <dd>
              <Link to={partPath(one.part_id)}>
                {one.article_number} {one.part_name}
              </Link>
            </dd>
          </>
        )}
        {one.work_order_id && (
          <>
            <dt>Order</dt>
            <dd>
              {sourcePath({ kind: "work_order", id: one.work_order_id }, role) ? (
                <Link to={sourcePath({ kind: "work_order", id: one.work_order_id }, role)!}>{one.order_number}</Link>
              ) : (
                one.order_number
              )}
            </dd>
          </>
        )}
        {one.machine_label && (
          <>
            <dt>Maskin</dt>
            <dd>{one.machine_label}</dd>
          </>
        )}
        {one.location_id && (
          <>
            <dt>Plats</dt>
            <dd>
              <Link to={locationPath(one.location_id)}>{one.location_name}</Link>
            </dd>
          </>
        )}
        {one.quantity !== null && (
          <>
            <dt>Antal</dt>
            <dd>{formatQuantity(one.quantity, one.unit ?? "")}</dd>
          </>
        )}
        {one.amount !== null && (
          <>
            <dt>Möjligt värde</dt>
            <dd>
              {formatMoney(one.amount)} <small className="job-muted">till {one.amount_basis === "sales" ? "försäljningspris" : "inköpspris"}</small>
            </dd>
          </>
        )}
        {one.confirmed_amount !== null && (
          <>
            <dt>Tillagt på underlaget</dt>
            <dd>{formatMoney(one.confirmed_amount)}</dd>
          </>
        )}
        {one.confidence && (
          <>
            <dt>Hur säkert</dt>
            <dd>{CONFIDENCE_LABELS[one.confidence]}</dd>
          </>
        )}
        <dt>Upptäckt</dt>
        <dd>
          {formatDateTime(one.detected_at)}
          {one.created_name ? ` av ${one.created_name}` : ""}
          {one.occurrences > 1 ? `, ${one.occurrences} gånger` : ""}
        </dd>
        {one.reasons.length > 0 && (
          <>
            <dt>Därför {SEVERITY_LABELS[one.severity].toLowerCase()}</dt>
            <dd>{one.reasons.join(". ")}</dd>
          </>
        )}
      </dl>

      {active && one.action && (
        <p className="deviation-action">
          <strong>Gör så här:</strong> {one.action}
        </p>
      )}
      {active && one.causes.length > 0 && !one.cause && (
        <details className="deviation-more">
          <summary>Möjliga orsaker</summary>
          <ul>
            {one.causes.map((cause) => (
              <li key={cause}>{cause}</li>
            ))}
          </ul>
        </details>
      )}
      {sources.length > 0 && (
        <details className="deviation-more">
          <summary>Underlag</summary>
          <ul>
            {sources.map((source) => {
              const to = sourcePath(source, role);
              return <li key={`${source.kind}:${source.id}:${source.label}`}>{to ? <Link to={to}>{source.label}</Link> : source.label}</li>;
            })}
          </ul>
        </details>
      )}

      {error && <p className="job-error">{error}</p>}
      {notice && (
        <p className="job-note ok" role="status">
          {notice}
        </p>
      )}

      {handles && active && one.kind === "missing_material" && <MaterialActions deviation={one} busy={busy} act={act} />}

      {handles && (
        <>
          {active && (
            <div className="form-grid">
              <label className="job-field">
                <span>Ansvarig</span>
                <select
                  value={one.assigned_to ?? ""}
                  disabled={busy}
                  onChange={(event) => void send(path, "PATCH", { assigned_to: event.target.value || null })}
                >
                  <option value="">Ingen</option>
                  {one.assigned_to && !one.people.some((person) => person.id === one.assigned_to) && (
                    <option value={one.assigned_to}>{one.assigned_name}</option>
                  )}
                  {one.people.map((person) => (
                    <option key={person.id} value={person.id}>
                      {person.name}
                    </option>
                  ))}
                </select>
              </label>
              {one.group !== "billing" && (
                <label className="job-field">
                  <span>Orsak</span>
                  <select value={one.cause ?? ""} disabled={busy} onChange={(event) => void send(path, "PATCH", { cause: event.target.value || null })}>
                    <option value="">Inte utredd</option>
                    {Object.entries(COUNT_REASON_LABELS).map(([value, label]) => (
                      <option key={value} value={value}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
              )}
            </div>
          )}
          <form
            onSubmit={(event: FormEvent) => {
              event.preventDefault();
              if (busy || !comment.trim()) return;
              void send(`${path}/comments`, "POST", { comment: comment.trim() }).then((sent) => {
                if (sent) setComment("");
              });
            }}
          >
            <label className="job-field">
              <span>Kommentar</span>
              <textarea rows={2} maxLength={2000} value={comment} onChange={(event) => setComment(event.target.value)} />
            </label>
            <div className="job-row wrap">
              {active ? (
                <>
                  {one.kind !== "missing_material" && (
                    <>
                      <button type="button" className="button primary" disabled={busy} onClick={() => setStatus("resolved", "Avvikelsen är avslutad.")}>
                        Markera åtgärdad
                      </button>
                      <button type="button" className="button secondary" disabled={busy} onClick={() => setStatus("dismissed", "Avvikelsen är avvisad.")}>
                        Avvisa
                      </button>
                      {one.status === "open" && (
                        <button type="button" className="button secondary" disabled={busy} onClick={() => setStatus("investigating", "Markerad som under utredning.")}>
                          Utred
                        </button>
                      )}
                    </>
                  )}
                  {one.part_id && one.group !== "billing" && can(role, "count_stock") && (
                    <button
                      type="button"
                      className="button secondary"
                      disabled={busy}
                      onClick={() =>
                        void send(`${path}/recount`, "POST", { comment: comment.trim() || null }, "Artikeln är markerad för räkning. Den kommer med när ni räknar markerade artiklar.").then(
                          (sent) => sent && setComment(""),
                        )
                      }
                    >
                      <ListChecks size={18} aria-hidden="true" /> Begär omräkning
                    </button>
                  )}
                </>
              ) : (
                <button type="button" className="button secondary" disabled={busy} onClick={() => setStatus("open", "Avvikelsen är öppen igen.")}>
                  Öppna igen
                </button>
              )}
              <button type="submit" className="button ghost" disabled={busy || !comment.trim()}>
                Spara kommentaren
              </button>
            </div>
          </form>
        </>
      )}

      <h3>Historik</h3>
      <ol className="review-log">
        {one.events.map((event) => {
          const text = eventText(event, COUNT_REASON_LABELS);
          return (
            <li key={event.id}>
              <strong>
                {EVENT_LABELS[event.kind] ?? "Ändrad"}
                {text ? `: ${text}` : ""}
              </strong>
              {event.comment && <p>{event.comment}</p>}
              <small className="job-muted">
                {event.user_name ?? "Havra"} · {formatDateTime(event.created_at)}
              </small>
            </li>
          );
        })}
      </ol>
    </section>
  );
}

export default DeviationView;
