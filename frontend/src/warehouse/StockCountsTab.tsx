import { useState } from "react";
import { useSearchParams } from "react-router";
import type { Part, StockCountKind, StockCountSummary, StockLocation, WorkshopUser } from "../shared/types";
import { byUserLabel, formatDateTime, userLabel } from "../shared/utils";
import { useUserDirectory } from "../shared/userDirectory";
import { locationLabel } from "../shared/locations";
import { COUNT_KIND_LABELS, COUNT_STATUS_LABELS, countedProgress, progressText, unknownText } from "./stockCounts";
import RecommendedCount from "./RecommendedCount";
import StockCountStart from "./StockCountStart";
import StockCountView, { type StockCountActions } from "./StockCountView";
import DataTable from "../shared/DataTable";

type Props = {
  counts: StockCountSummary[];
  parts: Part[];
  locations: StockLocation[];
  locationsById: Map<string, StockLocation>;
  currentUser: WorkshopUser;
  /** COUNT_STOCK: may start counts and count. */
  canCount: boolean;
  /** APPROVE_COUNTS: may send lines back and approve. */
  canApprove: boolean;
  actions: StockCountActions;
};

const KINDS: StockCountKind[] = ["full", "rolling", "flagged"];

const newestFirst = (a: StockCountSummary, b: StockCountSummary) => Date.parse(b.created_at) - Date.parse(a.created_at);

/** The counts: what is counted or waits for review now, as cards to go on
 * with, and the closed ones as a history. */
function StockCountsTab({ counts, parts, locations, locationsById, currentUser, canCount, canApprove, actions }: Props) {
  const userDirectory = useUserDirectory();
  // /lager/inventering?inventering=<id> opens a count, and ?starta=full (or
  // rolling, flagged) the form for a new one.
  const [params, setParams] = useSearchParams();
  const linked = params.get("inventering");
  const wanted = params.get("starta");
  const startKind = canCount && wanted !== null ? (KINDS.find((kind) => kind === wanted) ?? "full") : null;
  const [openId, setOpenId] = useState<string | null>(linked);
  const [seen, setSeen] = useState(params);
  if (params !== seen) {
    setSeen(params);
    if (linked) setOpenId(linked);
    else if (wanted !== null) setOpenId(null);
  }

  if (openId) {
    return (
      <StockCountView
        key={openId}
        countId={openId}
        parts={parts}
        locations={locations}
        locationsById={locationsById}
        currentUser={currentUser}
        canCount={canCount}
        canApprove={canApprove}
        actions={actions}
        onClose={() => {
          setOpenId(null);
          setParams({});
        }}
      />
    );
  }

  if (startKind) {
    return (
      <StockCountStart
        key={startKind}
        kind={startKind}
        locations={locations}
        actions={actions}
        onStarted={(count) => {
          setParams({});
          setOpenId(count.id);
        }}
        onCancel={() => setParams({})}
      />
    );
  }

  const open = counts.filter((count) => count.status === "review" || count.status === "counting").sort(newestFirst);
  const closed = counts.filter((count) => count.status === "approved" || count.status === "cancelled").sort(newestFirst);
  const scopeName = (id: string | null) => {
    if (!id) return "Alla platser";
    const location = locationsById.get(id);
    return location ? locationLabel(location) : "Okänd plats";
  };

  return (
    <div className="count-home">
      <section aria-labelledby="count-open-title">
        <div className="wh-card-head">
          <h2 id="count-open-title">Pågår nu</h2>
          {canCount && open.length > 0 && (
            <button type="button" className="button primary" onClick={() => setParams({ starta: "full" })}>
              Starta inventering
            </button>
          )}
        </div>
        {open.length === 0 ? (
          <div className="count-empty">
            <strong>Ingen inventering pågår</strong>
            <p>
              Välj vad som ska räknas, räkna hylla för hylla och skicka till granskning. Saldot ändras först när en
              administratör eller verkmästare som inte har räknat godkänner.
            </p>
            {canCount && (
              <button type="button" className="button primary" onClick={() => setParams({ starta: "full" })}>
                Starta inventering
              </button>
            )}
          </div>
        ) : (
          <ul className="count-cards">
            {open.map((count) => {
              const progress = countedProgress(count);
              const reviews = count.status === "review" && canApprove;
              const goesOn = count.status === "counting" && canCount;
              return (
                <li key={count.id} className="count-card">
                  <div className="count-card-head">
                    <strong>{count.name}</strong>
                    <span className={`count-status ${count.status}`}>{COUNT_STATUS_LABELS[count.status]}</span>
                  </div>
                  <span className="wh-muted">
                    {COUNT_KIND_LABELS[count.kind]}, {scopeName(count.location_id)}
                    {count.blind ? ", blindräkning" : ""}
                  </span>
                  <progress max={Math.max(count.line_count, 1)} value={count.counted_count} aria-label={progress.text} />
                  <span className="wh-muted">
                    {progressText(count)}
                    {count.open_unknown_count > 0 && `, ${unknownText(count.open_unknown_count)}`}. Startad{" "}
                    {formatDateTime(count.created_at)} av {byUserLabel(count.created_by, currentUser, userDirectory)}.
                  </span>
                  <button
                    type="button"
                    className={`button ${reviews || goesOn ? "primary" : "secondary"}`}
                    onClick={() => setOpenId(count.id)}
                  >
                    {goesOn ? "Fortsätt räkna" : reviews ? "Granska" : "Visa"}
                  </button>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      {canCount && (
        <RecommendedCount
          // What is being counted now is left out of the list.
          key={open.map((count) => count.id).join()}
          actions={actions}
          onStarted={(count) => setOpenId(count.id)}
        />
      )}

      {closed.length > 0 && (
        <section className="list-section" aria-labelledby="count-closed-title">
          <h2 id="count-closed-title">Avslutade inventeringar</h2>
          <div className="data-table-wrap">
            <DataTable className="data-table">
              <thead>
                <tr>
                  <th>Namn</th>
                  <th>Typ</th>
                  <th>Plats</th>
                  <th>Status</th>
                  <th>Räknat</th>
                  <th>Avslutad</th>
                  <th>Av</th>
                  <th aria-label="Öppna" />
                </tr>
              </thead>
              <tbody>
                {closed.map((count) => (
                  <tr key={count.id}>
                    <td>
                      <strong>{count.name}</strong>
                      {count.blind && <span className="count-badge">Blind</span>}
                    </td>
                    <td>{COUNT_KIND_LABELS[count.kind]}</td>
                    <td>{scopeName(count.location_id)}</td>
                    <td>
                      <span className={`count-status ${count.status}`}>{COUNT_STATUS_LABELS[count.status]}</span>
                    </td>
                    <td>{progressText(count)}</td>
                    <td>{formatDateTime(count.approved_at ?? count.cancelled_at)}</td>
                    <td>{userLabel(count.approved_by ?? count.cancelled_by, currentUser, userDirectory)}</td>
                    <td>
                      <button type="button" onClick={() => setOpenId(count.id)}>
                        Visa
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          </div>
        </section>
      )}
    </div>
  );
}

export default StockCountsTab;
