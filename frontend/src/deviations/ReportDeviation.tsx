import { useState, type FormEvent } from "react";
import { useApiClient, useApiQuery } from "../api/query";
import { workshopErrorMessage } from "../shared/messages";
import type { Part } from "../shared/types";
import PartPicker from "../warehouse/PartPicker";
import { REPORT_KINDS, SEVERITY_LABELS, type Deviation, type Severity } from "./deviations";

type Props = { onReported: (deviation: Deviation) => void; onCancel: () => void };

// Something a person has seen that the app has not found.
function ReportDeviation({ onReported, onCancel }: Props) {
  const { request } = useApiClient();
  const parts = useApiQuery<Part[]>("/workshop/parts").data ?? [];
  const [kind, setKind] = useState("count_difference");
  const [part, setPart] = useState<Part | null>(null);
  const [description, setDescription] = useState("");
  const [severity, setSeverity] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !description.trim()) return;
    setBusy(true);
    setError("");
    try {
      onReported(
        (await request("/workshop/deviations", {
          method: "POST",
          body: JSON.stringify({ kind, description: description.trim(), part_id: part?.id ?? null, severity: severity || null }),
        })) as Deviation,
      );
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte rapportera avvikelsen."));
      setBusy(false);
    }
  }

  return (
    <form className="job-card job-form" onSubmit={(event) => void submit(event)}>
      <h2>Rapportera avvikelse</h2>
      <div className="form-grid">
        <label className="job-field">
          <span>Vad gäller det?</span>
          <select value={kind} onChange={(event) => setKind(event.target.value)}>
            {REPORT_KINDS.map((each) => (
              <option key={each.kind} value={each.kind}>
                {each.label}
              </option>
            ))}
          </select>
        </label>
        <label className="job-field">
          <span>Allvarlighetsgrad</span>
          <select value={severity} onChange={(event) => setSeverity(event.target.value)}>
            <option value="">Låt Havra bedöma</option>
            {(["critical", "high", "medium", "low"] as Severity[]).map((each) => (
              <option key={each} value={each}>
                {SEVERITY_LABELS[each]}
              </option>
            ))}
          </select>
        </label>
      </div>
      <div className="job-field">
        <span>Artikel (valfri)</span>
        <PartPicker parts={parts} selectedPart={part} onSelect={setPart} disabled={busy} />
      </div>
      <label className="job-field">
        <span>Vad har du sett?</span>
        <textarea rows={3} maxLength={2000} required value={description} onChange={(event) => setDescription(event.target.value)} />
      </label>
      {error && <p className="job-error">{error}</p>}
      <div className="job-row wrap">
        <button type="submit" className="button primary" disabled={busy || !description.trim()}>
          Skicka rapporten
        </button>
        <button type="button" className="button ghost" onClick={onCancel}>
          Avbryt
        </button>
      </div>
    </form>
  );
}

export default ReportDeviation;
