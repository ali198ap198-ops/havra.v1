import { useState } from "react";
import { useApiClient, useApiQuery } from "../api/query";
import DownloadButton from "../shared/DownloadButton";
import { workshopErrorMessage } from "../shared/messages";
import { formatDateTime, personName } from "../shared/utils";
import ControlTable from "./ControlTable";
import {
  ENTITY_LABELS,
  RUN_STATUS,
  SYSTEM_LABELS,
  fieldLabel,
  keptText,
  runCounts,
  undoText,
  type ImportRun,
  type ImportRunDetail,
  type UndoReport,
} from "./setupImport";

const BASE = "/workshop/setup-import/runs";

/** Every import that was saved, with a way back. */
function HistoryTab() {
  const query = useApiQuery<ImportRun[]>(BASE);
  const [open, setOpen] = useState<string | null>(null);
  const runs = query.data;
  return (
    <section className="job-card">
      <h2>Importhistorik</h2>
      <p className="job-note">
        Varje import sparas med vad som ändrades och lagret före och efter. En import kan ångras; det som har ändrats eller
        använts sedan dess behålls.
      </p>
      {query.error && !runs ? (
        <p className="job-error-text">{workshopErrorMessage(query.error, "Kunde inte hämta historiken.")}</p>
      ) : !runs ? (
        <p className="muted">Hämtar historiken...</p>
      ) : runs.length === 0 ? (
        <p className="muted">Ingen fil har lästs in än.</p>
      ) : (
        <ul className="setup-list setup-runs">
          {runs.map((run) => (
            <li key={run.id}>
              <button type="button" className="setup-run" aria-expanded={open === run.id} onClick={() => setOpen(open === run.id ? null : run.id)}>
                <span>
                  <strong>{run.file_name}</strong>
                  <small className="muted">
                    {ENTITY_LABELS[run.entity].short}
                    {run.supplier_name && ` från ${run.supplier_name}`}
                    {run.system !== "other" && ` från ${SYSTEM_LABELS[run.system]}`} · {formatDateTime(run.created_at)}
                    {run.created_by && ` · ${personName(run.created_by)}`}
                  </small>
                  <small>{runCounts(run.counts)}</small>
                </span>
                <span className={`status-pill ${RUN_STATUS[run.status].tone}`}>{RUN_STATUS[run.status].label}</span>
              </button>
              {open === run.id && <RunDetail id={run.id} />}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}

function RunDetail({ id }: { id: string }) {
  const { request } = useApiClient();
  const query = useApiQuery<ImportRunDetail>(`${BASE}/${id}`);
  const [report, setReport] = useState<UndoReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const run = query.data;
  if (!run) {
    return <p className="muted">{query.error ? workshopErrorMessage(query.error, "Kunde inte hämta importen.") : "Hämtar..."}</p>;
  }

  async function undo(save: boolean) {
    setBusy(true);
    setError("");
    try {
      setReport((await request(`${BASE}/${id}/${save ? "undo" : "undo-check"}`, { method: "POST", queue: false })) as UndoReport);
    } catch (err) {
      setError(workshopErrorMessage(err, "Importen kunde inte ångras."));
    } finally {
      setBusy(false);
    }
  }

  const changed = run.changes.filter((change) => !change.created);
  return (
    <div className="setup-run-detail">
      <ControlTable control={run.control} />
      <p className="job-note">
        Kolumner: {Object.entries(run.mapping).map(([field, column]) => `${fieldLabel(run.entity, field)} = ${column}`).join(", ")}.
      </p>
      {changed.length > 0 && (
        <details>
          <summary>Det här ändrades</summary>
          <ul className="setup-changes">
            {changed.map((change) => (
              <li key={change.label}>
                <strong>{change.label}</strong>
                <small className="muted">
                  {Object.entries(change.fields)
                    .filter(([field]) => !field.endsWith("_id"))
                    .map(([field, value]) => `${fieldLabel(run.entity, field)}: ${value.from ?? "tomt"} → ${value.to ?? "tomt"}`)
                    .join(", ")}
                </small>
              </li>
            ))}
          </ul>
        </details>
      )}
      {run.undone_at && (
        <p className="job-note">
          Ångrad {formatDateTime(run.undone_at)}
          {run.undone_by && ` av ${personName(run.undone_by)}`}.
        </p>
      )}
      {report && (
        <div className="setup-undo" role="status">
          {undoText(report).map((line) => (
            <p key={line}>{line}</p>
          ))}
          {report.examples.length > 0 && (
            <ul>
              {report.examples.slice(0, 20).map((kept) => (
                <li key={`${kept.object_type} ${kept.label}`}>{keptText(kept)}</li>
              ))}
            </ul>
          )}
        </div>
      )}
      {error && (
        <p className="job-error-text" role="alert">
          {error}
        </p>
      )}
      <div className="job-actions">
        {run.has_skipped && (
          <DownloadButton className="button secondary" fileName="overhoppade-rader.csv" fetchFile={() => request(`${BASE}/${id}/skipped.csv`)}>
            Ladda ner överhoppade rader
          </DownloadButton>
        )}
        {run.status === "done" &&
          (report && !report.saved ? (
            <>
              <button type="button" className="button danger" disabled={busy || report.undone + report.zeroed === 0} onClick={() => void undo(true)}>
                {busy ? "Ångrar..." : "Ja, ångra importen"}
              </button>
              <button type="button" className="button secondary" disabled={busy} onClick={() => setReport(null)}>
                Behåll importen
              </button>
            </>
          ) : (
            !report && (
              <button type="button" className="button secondary" disabled={busy} onClick={() => void undo(false)}>
                {busy ? "Kontrollerar..." : "Ångra importen"}
              </button>
            )
          ))}
      </div>
    </div>
  );
}

export default HistoryTab;
