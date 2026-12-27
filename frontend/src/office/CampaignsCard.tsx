import { useState, type FormEvent } from "react";
import { Plus } from "lucide-react";
import { useApiQuery } from "../api/query";
import { campaignText } from "../shared/jobLogic";
import { todayIso } from "../shared/lots";
import { workshopErrorMessage } from "../shared/messages";
import type { ApiRequest } from "../shared/types";
import type { Campaign } from "../shared/jobTypes";
import { parsePercent } from "./billingLogic";

type Props = { apiRequest: ApiRequest; canEdit: boolean };

// Discounts for a time, such as a winter campaign. Orders booked in the
// period keep the discount however late the work is done.
function CampaignsCard({ apiRequest, canEdit }: Props) {
  const query = useApiQuery<Campaign[]>("/workshop/campaigns");
  const [adding, setAdding] = useState(false);
  const [name, setName] = useState("");
  const [percent, setPercent] = useState("10");
  const [from, setFrom] = useState(todayIso);
  const [to, setTo] = useState("");
  const [labor, setLabor] = useState(true);
  const [parts, setParts] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const parsed = parsePercent(percent);
  const value = "value" in parsed && Number(parsed.value) > 0 ? parsed.value : null;
  const ready = name.trim() !== "" && value !== null && from !== "" && to !== "" && from <= to && (labor || parts);
  const campaigns = (query.data ?? []).filter((campaign) => !campaign.archived_at);
  const today = todayIso();

  async function send(path: string, body?: unknown): Promise<boolean> {
    setBusy(true);
    setError("");
    try {
      await apiRequest(path, { method: "POST", ...(body ? { body: JSON.stringify(body) } : {}) });
      return true;
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte spara kampanjen."));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!ready || busy) return;
    if (await send("/workshop/campaigns", { name: name.trim(), percent: value, starts_on: from, ends_on: to, on_labor: labor, on_parts: parts })) {
      setAdding(false);
      setName("");
    }
  }

  return (
    <section className="job-card">
      <h2>Kampanjer</h2>
      <p className="job-note">Order som bokas under perioden kan få rabatten med ett tryck, även om jobbet görs senare.</p>
      {campaigns.length > 0 && (
        <ul className="planned-list">
          {campaigns.map((campaign) => (
            <li key={campaign.id}>
              <span>
                <strong>{campaign.name}</strong> {campaignText(campaign)}
                <small className="job-muted">
                  {" "}
                  · bokas {campaign.starts_on} till {campaign.ends_on}
                  {campaign.ends_on < today ? " (slut)" : campaign.starts_on > today ? " (har inte börjat)" : ""}
                </small>
              </span>
              {canEdit && (
                <button type="button" className="link-button" disabled={busy} onClick={() => void send(`/workshop/campaigns/${campaign.id}/archive`)}>
                  Avsluta
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {error && <p className="job-error">{error}</p>}
      {canEdit && !adding && (
        <button type="button" className="button secondary" onClick={() => setAdding(true)}>
          <Plus size={18} aria-hidden="true" /> Ny kampanj
        </button>
      )}
      {adding && (
        <form className="job-form" onSubmit={(event) => void submit(event)}>
          <div className="form-grid">
            <label className="job-field">
              <span>Namn</span>
              <input value={name} maxLength={100} autoFocus placeholder="T.ex. Vinterkampanj" onChange={(event) => setName(event.target.value)} />
            </label>
            <label className="job-field">
              <span>Rabatt (%)</span>
              <input value={percent} inputMode="decimal" onChange={(event) => setPercent(event.target.value)} />
            </label>
            <label className="job-field">
              <span>Bokas från</span>
              <input type="date" value={from} onChange={(event) => setFrom(event.target.value)} />
            </label>
            <label className="job-field">
              <span>Bokas senast</span>
              <input type="date" value={to} min={from} onChange={(event) => setTo(event.target.value)} />
            </label>
          </div>
          <div className="job-row wrap">
            <label className="job-check">
              <input type="checkbox" checked={labor} onChange={(event) => setLabor(event.target.checked)} /> Timmar
            </label>
            <label className="job-check">
              <input type="checkbox" checked={parts} onChange={(event) => setParts(event.target.checked)} /> Artiklar
            </label>
          </div>
          {"problem" in parsed && <p className="job-note warn">{parsed.problem}</p>}
          <div className="job-row">
            <button type="submit" className="button primary" disabled={!ready || busy}>
              Spara kampanjen
            </button>
            <button type="button" className="button ghost" onClick={() => setAdding(false)}>
              Avbryt
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

export default CampaignsCard;
