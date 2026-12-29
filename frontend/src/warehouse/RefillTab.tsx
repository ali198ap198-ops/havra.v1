import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { useApiClient, useApiQuery } from "../api/query";
import { locationPath } from "../app/navigation";
import { newIdempotencyKey } from "../api/idempotency";
import type {
  LocationLevel,
  Part,
  PickListJob,
  StockLocation,
  StockTransferCreate,
  UnusedPart,
  WorkshopUser,
} from "../shared/types";
import { workshopErrorMessage } from "../shared/messages";
import { formatQuantity, parseQuantity } from "../shared/quantities";
import { isActive, locationLabel, vehicleOf } from "../shared/locations";
import { todayIso, trackingOf } from "../shared/lots";
import { userLabel } from "../shared/utils";
import { useUserDirectory } from "../shared/userDirectory";
import PartPicker from "./PartPicker";
import { PICK_RANGES, jobsShort, nextWorkday, pickTotals } from "./pickList";
import DataTable from "../shared/DataTable";

type Props = {
  parts: Part[];
  partsById: Map<string, Part>;
  locations: StockLocation[];
  currentUser: WorkshopUser;
  // May set van levels (manage parts).
  canManage: boolean;
  // May move stock.
  canMove: boolean;
  onTransfer: (payload: StockTransferCreate, idempotencyKey: string) => Promise<unknown>;
};

/**
 * Fyll på bilar: the pick list (parts planned on tomorrow's jobs, into the
 * technician's van) and refilling a van up to its levels. Both are
 * ordinary transfers. Parts with batch or serial numbers are moved under
 * "Flytta varor", where the lots are chosen.
 */
function RefillTab({ parts, partsById, locations, currentUser, canManage, canMove, onTransfer }: Props) {
  const vans = locations.filter((location) => location.kind === "vehicle" && isActive(location));
  const [vanId, setVanId] = useState(() => vehicleOf(locations, currentUser.id)?.id ?? vans[0]?.id ?? "");
  const [day, setDay] = useState(() => nextWorkday(todayIso()));
  const placeName = (id: string | null) => {
    const location = locations.find((item) => item.id === id);
    return location ? locationLabel(location) : "–";
  };

  return (
    <div className="refill">
      <PickList
        day={day}
        onDay={setDay}
        partsById={partsById}
        currentUser={currentUser}
        canMove={canMove}
        placeName={placeName}
        onTransfer={onTransfer}
      />
      <section className="panel-card">
        <div className="workshop-list-heading">
          <h2>Fyll på en servicebil</h2>
          {vans.length > 0 && (
            <select className="panel-select" value={vanId} onChange={(event) => setVanId(event.target.value)} aria-label="Servicebil">
              {vans.map((van) => (
                <option key={van.id} value={van.id}>
                  {locationLabel(van)}
                </option>
              ))}
            </select>
          )}
        </div>
        {vans.length === 0 ? (
          <p className="part-picker-hint">Det finns inga servicebilar. Lägg till dem under Platser.</p>
        ) : (
          vanId && (
            <>
              <VanLevels
                key={vanId}
                vanId={vanId}
                parts={parts}
                partsById={partsById}
                canManage={canManage}
                canMove={canMove}
                placeName={placeName}
                onTransfer={onTransfer}
              />
              <Unused
                key={`unused ${vanId}`}
                vanId={vanId}
                partsById={partsById}
                canMove={canMove}
                placeName={placeName}
                onTransfer={onTransfer}
              />
              <p>
                <Link to={locationPath(vanId)}>Bilens innehåll och historik</Link>
              </p>
            </>
          )
        )}
      </section>
    </div>
  );
}

type Move = { partId: string; from: string; to: string; quantity: number };

/** Moves one after another; each keeps its key until it succeeds, so a
 * retry never moves twice. Returns how many went through. */
async function moveAll(
  moves: Move[],
  keys: Map<string, string>,
  onTransfer: Props["onTransfer"],
): Promise<number> {
  let done = 0;
  for (const move of moves) {
    const id = `${move.partId}:${move.from}:${move.to}`;
    const key = keys.get(id) ?? newIdempotencyKey();
    keys.set(id, key);
    await onTransfer(
      { part_id: move.partId, from_location_id: move.from, to_location_id: move.to, quantity: move.quantity },
      key,
    );
    keys.delete(id);
    done += 1;
  }
  return done;
}

function PickList({
  day,
  onDay,
  partsById,
  currentUser,
  canMove,
  placeName,
  onTransfer,
}: {
  day: string;
  onDay: (day: string) => void;
  partsById: Map<string, Part>;
  currentUser: WorkshopUser;
  canMove: boolean;
  placeName: (id: string | null) => string;
  onTransfer: Props["onTransfer"];
}) {
  const userDirectory = useUserDirectory();
  const [days, setDays] = useState(1);
  const query = useApiQuery<PickListJob[]>(day ? `/workshop/pick-list?date=${day}&days=${days}` : null);
  const [busy, setBusy] = useState("");
  const [message, setMessage] = useState<{ text: string; ok: boolean } | null>(null);
  const [keys] = useState(() => new Map<string, string>());

  async function pick(job: PickListJob) {
    if (!job.van_location_id) return;
    const moves = job.lines
      .filter((line) => line.to_pick > 0 && line.available > 0 && trackingOf(partsById.get(line.part_id)) === "none")
      .map((line) => ({
        partId: line.part_id,
        from: line.source_location_id,
        to: job.van_location_id as string,
        // Never more than the shelf has left for this job.
        quantity: Math.min(line.to_pick, line.available),
      }));
    await move(job, moves);
  }

  async function move(job: PickListJob, moves: Move[]) {
    setBusy(job.work_order_id);
    setMessage(null);
    try {
      const done = await moveAll(moves, keys, onTransfer);
      setMessage({ text: `Order ${job.order_number}: ${done} artiklar lagda i ${placeName(job.van_location_id)}.`, ok: true });
    } catch (err) {
      setMessage({ text: workshopErrorMessage(err, "Kunde inte flytta allt. Försök igen."), ok: false });
    } finally {
      setBusy("");
    }
  }

  const jobs = query.data ?? [];
  const totals = pickTotals(jobs);
  const short = jobsShort(jobs);
  return (
    <section className="panel-card">
      <div className="workshop-list-heading">
        <h2>Plocklista</h2>
        <label className="pick-day">
          Jobb planerade
          <input type="date" className="panel-select" value={day} onChange={(event) => onDay(event.target.value)} />
          <select className="panel-select" aria-label="Hur många dagar" value={days} onChange={(event) => setDays(Number(event.target.value))}>
            {PICK_RANGES.map((range) => (
              <option key={range.days} value={range.days}>
                {range.label}
              </option>
            ))}
          </select>
        </label>
      </div>
      <p className="part-picker-hint">
        Material som är planerat på jobben men saknas i teknikerns bil. Plocka det och tryck "Lägg i bilen", så flyttas
        saldot dit. Samma vara räknas aldrig till två jobb: det jobb som är planerat först får den.
      </p>
      {short.length > 0 && (
        <div className="notice error" role="status">
          Material saknas till {short.length === 1 ? "ett jobb" : `${short.length} jobb`}: order{" "}
          {short.map((job) => job.order_number).join(", ")}. Lös det innan bilen åker.
        </div>
      )}
      {jobs.length > 1 && totals.length > 0 && (
        <details className="pick-totals">
          <summary>Allt som ska plockas till de {jobs.length} jobben ({totals.length} artiklar)</summary>
          <div className="data-table-wrap">
            <DataTable className="data-table">
              <thead>
                <tr>
                  <th>Artikel</th>
                  <th>Att plocka</th>
                  <th>Från</th>
                  <th>Jobb</th>
                </tr>
              </thead>
              <tbody>
                {totals.map((total) => (
                  <tr key={total.part_id}>
                    <td>
                      {total.article_number} {total.name}
                    </td>
                    <td>
                      {formatQuantity(total.to_pick, total.unit)}
                      {total.missing > 0 && <span className="workshop-warning-text"> {formatQuantity(total.missing, total.unit)} saknas</span>}
                    </td>
                    <td>{placeName(total.source_location_id)}</td>
                    <td>{total.jobs}</td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          </div>
        </details>
      )}
      {query.error ? (
        <div className="notice error">{workshopErrorMessage(query.error, "Kunde inte hämta plocklistan.")}</div>
      ) : !query.data ? (
        <p className="part-picker-hint">Hämtar plocklistan...</p>
      ) : jobs.length === 0 ? (
        <p>{days === 1 ? "Inget planerat material för den dagen." : "Inget planerat material för de dagarna."}</p>
      ) : (
        jobs.map((job) => {
          const left = job.lines.filter((line) => line.to_pick > 0);
          const tracked = left.filter((line) => trackingOf(partsById.get(line.part_id)) !== "none");
          return (
            <div key={job.work_order_id} className="pick-job">
              <h3>
                Order {job.order_number}
                {job.customer_name ? ` · ${job.customer_name}` : ""}
                <span className="part-picker-hint">
                  {" "}
                  {days > 1 && `· ${job.planned_date} `}· {job.assigned_to ? userLabel(job.assigned_to, currentUser, userDirectory) : "ingen tekniker"}
                  {job.van_location_id ? ` · ${placeName(job.van_location_id)}` : " · ingen servicebil"}
                </span>
              </h3>
              {job.description && <p className="part-picker-hint">{job.description}</p>}
              <div className="data-table-wrap">
                <DataTable className="data-table">
                  <thead>
                    <tr>
                      <th>Artikel</th>
                      <th>Planerat</th>
                      <th>Att plocka</th>
                      <th>Från</th>
                      <th>I bilen</th>
                    </tr>
                  </thead>
                  <tbody>
                    {job.lines.map((line) => (
                      <tr key={line.part_id} className={line.to_pick === 0 ? "pick-done" : ""}>
                        <td>
                          {line.article_number} {line.name}
                        </td>
                        <td>{formatQuantity(line.planned, line.unit)}</td>
                        <td>
                          {line.to_pick === 0 ? "Klart" : formatQuantity(line.to_pick, line.unit)}
                          {line.missing > 0 && (
                            <span className="workshop-warning-text"> {formatQuantity(line.missing, line.unit)} saknas.</span>
                          )}
                          {line.elsewhere.map((place) => (
                            <span key={place.location_id} className="pick-elsewhere">
                              {formatQuantity(place.quantity, line.unit)} finns i {placeName(place.location_id)}
                              {canMove && job.van_location_id && trackingOf(partsById.get(line.part_id)) === "none" && (
                                <button
                                  type="button"
                                  className="link-button"
                                  disabled={busy !== ""}
                                  onClick={() =>
                                    void move(job, [
                                      { partId: line.part_id, from: place.location_id, to: job.van_location_id as string, quantity: place.quantity },
                                    ])
                                  }
                                >
                                  Flytta till bilen
                                </button>
                              )}
                            </span>
                          ))}
                          {line.missing > 0 && line.elsewhere.length === 0 && <span className="pick-elsewhere">Finns ingen annanstans. Beställ.</span>}
                        </td>
                        <td>
                          {placeName(line.source_location_id)} ({formatQuantity(line.source_stock, line.unit)})
                        </td>
                        <td>{line.van_stock === null ? "–" : formatQuantity(line.van_stock, line.unit)}</td>
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
              </div>
              {tracked.length > 0 && (
                <p className="part-picker-hint">
                  {tracked.map((line) => line.article_number).join(", ")} har batch- eller serienummer: flytta under "Flytta
                  varor".
                </p>
              )}
              {canMove && job.van_location_id && left.some((line) => line.available > 0 && !tracked.includes(line)) && (
                <button type="button" className="button primary" disabled={busy !== ""} onClick={() => void pick(job)}>
                  {busy === job.work_order_id ? "Flyttar..." : "Lägg i bilen"}
                </button>
              )}
            </div>
          );
        })
      )}
      {message && <div className={`notice ${message.ok ? "success" : "error"}`}>{message.text}</div>}
    </section>
  );
}

/** What lies in the van without being needed there, with a way back. */
function Unused({
  vanId,
  partsById,
  canMove,
  placeName,
  onTransfer,
}: Pick<Props, "partsById" | "canMove" | "onTransfer"> & { vanId: string; placeName: (id: string | null) => string }) {
  const query = useApiQuery<UnusedPart[]>(`/workshop/locations/${vanId}/unused`);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; ok: boolean } | null>(null);
  const [keys] = useState(() => new Map<string, string>());
  const rows = query.data ?? [];

  async function putBack(row: UnusedPart) {
    setBusy(true);
    setMessage(null);
    try {
      await moveAll([{ partId: row.part_id, from: vanId, to: row.target_location_id, quantity: row.surplus }], keys, onTransfer);
      setMessage({ text: `${row.article_number} är tillbaka i ${placeName(row.target_location_id)}.`, ok: true });
    } catch (err) {
      setMessage({ text: workshopErrorMessage(err, "Kunde inte flytta tillbaka. Försök igen."), ok: false });
    } finally {
      setBusy(false);
    }
  }

  if (query.error) return <div className="notice error">{workshopErrorMessage(query.error, "Kunde inte hämta oanvänt material.")}</div>;
  if (rows.length === 0 && !message) return null;
  return (
    <details className="van-unused">
      <summary>Oanvänt material i bilen ({rows.length})</summary>
      <p className="part-picker-hint">
        Mer än bilens nivå och mer än teknikerns öppna jobb behöver. Kolla att det verkligen ligger där innan du flyttar tillbaka.
      </p>
      <ul className="van-unused-list">
        {rows.map((row) => (
          <li key={row.part_id}>
            <span>
              {row.article_number} {row.name}: {formatQuantity(row.surplus, row.unit)} av {formatQuantity(row.stock, row.unit)}
            </span>
            {canMove &&
              (trackingOf(partsById.get(row.part_id)) === "none" ? (
                <button type="button" className="link-button" disabled={busy} onClick={() => void putBack(row)}>
                  Lägg tillbaka i {placeName(row.target_location_id)}
                </button>
              ) : (
                <span className="part-picker-hint">Flytta under ”Flytta varor”</span>
              ))}
          </li>
        ))}
      </ul>
      {message && <div className={`notice ${message.ok ? "success" : "error"}`}>{message.text}</div>}
    </details>
  );
}

function VanLevels({
  vanId,
  parts,
  partsById,
  canManage,
  canMove,
  placeName,
  onTransfer,
}: {
  vanId: string;
  parts: Part[];
  partsById: Map<string, Part>;
  canManage: boolean;
  canMove: boolean;
  placeName: (id: string | null) => string;
  onTransfer: Props["onTransfer"];
}) {
  const client = useApiClient();
  const path = `/workshop/locations/${vanId}/levels`;
  const query = useApiQuery<LocationLevel[]>(path);
  const [adding, setAdding] = useState<Part | null>(null);
  const [minText, setMinText] = useState("");
  const [maxText, setMaxText] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ text: string; ok: boolean } | null>(null);
  const [keys] = useState(() => new Map<string, string>());

  const rows = query.data ?? [];
  const movable = (row: LocationLevel) =>
    row.refill > 0 && row.source_location_id !== null && row.source_stock > 0 && trackingOf(partsById.get(row.part_id)) === "none";
  const refills = rows.filter(movable);

  async function saveLevel(partId: string, min: number | null, max: number | null) {
    setBusy(true);
    setMessage(null);
    try {
      await client.request(`${path}/${partId}`, {
        method: "PUT",
        body: JSON.stringify({ min_level: min, max_level: max }),
      });
      return true;
    } catch (err) {
      setMessage({ text: workshopErrorMessage(err, "Kunde inte spara nivån."), ok: false });
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function add(event: FormEvent) {
    event.preventDefault();
    if (!adding) return;
    const min = parseQuantity(minText, adding, true);
    const max = parseQuantity(maxText, adding, false);
    if (min === null || max === null) {
      setMessage({ text: "Ange minsta och högsta antal, t.ex. 2 och 6.", ok: false });
      return;
    }
    if (await saveLevel(adding.id, min, max)) {
      setAdding(null);
      setMinText("");
      setMaxText("");
    }
  }

  async function refillAll(selection: LocationLevel[]) {
    setBusy(true);
    setMessage(null);
    try {
      const done = await moveAll(
        // Never more than the shelf has.
        selection.map((row) => ({
          partId: row.part_id,
          from: row.source_location_id as string,
          to: vanId,
          quantity: Math.min(row.refill, row.source_stock),
        })),
        keys,
        onTransfer,
      );
      setMessage({ text: `Fyllde på ${done} ${done === 1 ? "artikel" : "artiklar"}.`, ok: true });
    } catch (err) {
      setMessage({ text: workshopErrorMessage(err, "Kunde inte fylla på allt. Försök igen."), ok: false });
    } finally {
      setBusy(false);
    }
  }

  if (query.error) return <div className="notice error">{workshopErrorMessage(query.error, "Kunde inte hämta nivåerna.")}</div>;
  if (!query.data) return <p className="part-picker-hint">Hämtar...</p>;

  return (
    <>
      <p className="part-picker-hint">
        Under minsta antal fylls artikeln på upp till högsta antal, från sin plats i lagret.
      </p>
      {rows.length === 0 ? (
        <p>Inga nivåer för den här bilen än.</p>
      ) : (
        <div className="data-table-wrap">
          <DataTable className="data-table">
            <thead>
              <tr>
                <th>Artikel</th>
                <th>I bilen</th>
                <th>Min / max</th>
                <th>Fyll på</th>
                {canManage && <th aria-label="Ta bort" />}
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={row.part_id}>
                  <td>
                    {row.article_number} {row.name}
                  </td>
                  <td className={row.stock < row.min_level ? "workshop-warning-text" : ""}>{formatQuantity(row.stock, row.unit)}</td>
                  <td>
                    {formatQuantity(row.min_level, row.unit)} / {formatQuantity(row.max_level, row.unit)}
                  </td>
                  <td>
                    {row.refill > 0
                      ? `${formatQuantity(row.refill, row.unit)} från ${placeName(row.source_location_id)} (${formatQuantity(row.source_stock, row.unit)})`
                      : "–"}
                    {row.refill > row.source_stock && row.refill > 0 && (
                      <span className="workshop-warning-text"> Räcker inte i lagret.</span>
                    )}
                    {canMove && movable(row) && (
                      <>
                        {" "}
                        <button type="button" className="link-button" disabled={busy} onClick={() => void refillAll([row])}>
                          Fyll på
                        </button>
                      </>
                    )}
                  </td>
                  {canManage && (
                    <td>
                      <button type="button" className="link-button" disabled={busy} onClick={() => void saveLevel(row.part_id, null, null)}>
                        Ta bort
                      </button>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </DataTable>
        </div>
      )}
      {canMove && refills.length > 1 && (
        <button type="button" className="button primary" disabled={busy} onClick={() => void refillAll(refills)}>
          Fyll på allt ({refills.length} artiklar)
        </button>
      )}
      {canManage && (
        <form className="purchase-actions" onSubmit={add}>
          <div className="workshop-field">
            <span>Lägg till artikel</span>
            <PartPicker parts={parts.filter((part) => !rows.some((row) => row.part_id === part.id))} selectedPart={adding} onSelect={setAdding} />
          </div>
          <label>
            Minst
            <input className="panel-select quantity-input" inputMode="decimal" value={minText} onChange={(event) => setMinText(event.target.value)} />
          </label>
          <label>
            Högst
            <input className="panel-select quantity-input" inputMode="decimal" value={maxText} onChange={(event) => setMaxText(event.target.value)} />
          </label>
          <button type="submit" className="button secondary" disabled={busy || !adding}>
            Spara nivå
          </button>
        </form>
      )}
      {message && <div className={`notice ${message.ok ? "success" : "error"}`}>{message.text}</div>}
    </>
  );
}

export default RefillTab;
