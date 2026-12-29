import { useState } from "react";
import type { CountRisk, RecommendedCount as Recommended, StockCountDetail } from "../shared/types";
import { useApiQuery } from "../api/query";
import { formatMoney } from "../shared/jobLogic";
import { todayIso } from "../shared/lots";
import { workshopErrorMessage } from "../shared/messages";
import { formatQuantity } from "../shared/quantities";
import { MAX_ROLLING_PARTS, countableMinutes } from "./stockCounts";
import type { StockCountActions } from "./StockCountView";

const RISK_LABELS: Record<CountRisk, string> = { high: "Hög risk", medium: "Medelrisk", low: "Låg risk" };
const RISK_TONES: Record<CountRisk, string> = { high: "danger", medium: "warning", low: "info" };
const SHOWN = 6;

/** The parts the balance is least sure of, each with the reason. The count
 * itself is an ordinary one: counted, reviewed and approved by another. */
function RecommendedCount({ actions, onStarted }: { actions: StockCountActions; onStarted: (count: StockCountDetail) => void }) {
  const query = useApiQuery<Recommended>("/workshop/stock-counts/recommended");
  const [left, setLeft] = useState<ReadonlySet<string>>(new Set());
  const [all, setAll] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const found = query.data;

  if (query.error && !found) {
    return <div className="document-error">{workshopErrorMessage(query.error, "Kunde inte hämta vad som bör räknas.")}</div>;
  }
  if (!found) return <p className="wh-muted">Räknar ut vad som bör inventeras...</p>;

  const rows = all ? found.rows : found.rows.slice(0, SHOWN);
  const chosen = rows.filter((row) => !left.has(row.part_id));
  const minutes = countableMinutes(found.seconds_per_line, chosen);

  async function start() {
    if (saving || chosen.length === 0) return;
    setSaving(true);
    setError("");
    try {
      onStarted(
        await actions.create({
          name: `Rekommenderad inventering ${todayIso()}`,
          kind: "rolling",
          blind: false,
          location_id: null,
          parts: Math.min(chosen.length, MAX_ROLLING_PARTS),
          part_ids: chosen.map((row) => row.part_id),
        }),
      );
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte starta inventeringen."));
      setSaving(false);
    }
  }

  return (
    <section className="card recommended-count" aria-labelledby="recommended-title">
      <div className="wh-card-head">
        <h2 id="recommended-title">Rekommenderad inventering</h2>
        {found.rows.length > 0 && (
          <button type="button" className="button primary" onClick={() => void start()} disabled={saving || chosen.length === 0}>
            {saving ? "Startar..." : `Räkna ${chosen.length} ${chosen.length === 1 ? "artikel" : "artiklar"}`}
          </button>
        )}
      </div>
      {found.rows.length === 0 ? (
        <p className="wh-muted">Ingen artikel sticker ut som osäker just nu.</p>
      ) : (
        <>
          <p className="wh-muted">
            Artiklarna där saldot är mest osäkert, med orsak.{" "}
            {minutes !== null
              ? `Att räkna de valda tar cirka ${minutes} min, efter era tidigare räkningar.`
              : "Tiden kan beräknas när ni har räknat mer i appen."}
          </p>
          <ul className="recommended-list">
            {rows.map((row) => (
              <li key={row.part_id}>
                <label>
                  <input
                    type="checkbox"
                    checked={!left.has(row.part_id)}
                    disabled={saving}
                    onChange={(event) => {
                      const next = new Set(left);
                      if (event.target.checked) next.delete(row.part_id);
                      else next.add(row.part_id);
                      setLeft(next);
                    }}
                  />
                  <span className="recommended-text">
                    <strong>
                      {row.article_number} {row.name}
                    </strong>
                    <span>{row.reasons.join(". ")}.</span>
                    <span className="wh-muted">
                      {[
                        row.locations.join(", "),
                        `${formatQuantity(row.stock, row.unit)} enligt systemet`,
                        row.amount !== null &&
                          Number(row.amount) > 0 &&
                          `${formatMoney(row.amount)} ${row.amount_basis === "sales" ? "i försäljningspris" : "i inköp"}`,
                      ]
                        .filter(Boolean)
                        .join(" · ")}
                    </span>
                  </span>
                </label>
                <span className={`status-pill ${RISK_TONES[row.risk]}`}>{RISK_LABELS[row.risk]}</span>
              </li>
            ))}
          </ul>
          {!all && found.rows.length > SHOWN && (
            <button type="button" className="link-button show-all" onClick={() => setAll(true)}>
              Visa alla {found.rows.length}
            </button>
          )}
          {found.total > found.rows.length && all && (
            <p className="wh-muted">De {found.rows.length} mest osäkra av {found.total} visas.</p>
          )}
        </>
      )}
      {error && <div className="document-error">{error}</div>}
    </section>
  );
}

export default RecommendedCount;
