import { useState, type FormEvent } from "react";
import type { Part, PartCreate, StockCountUnknown, StockCountUnknownResolve, WorkshopUser } from "../shared/types";
import { workshopErrorMessage } from "../shared/messages";
import { byUserLabel, formatDateTime } from "../shared/utils";
import { useUserDirectory } from "../shared/userDirectory";
import PartPicker from "./PartPicker";
import { formatNumber } from "../shared/quantities";
import { trackingOf } from "../shared/lots";
import { COMMON_UNITS, EMPTY_DRAFT, partCreate } from "./partForm";
import { unknownsBlock } from "./stockCounts";

type Props = {
  unknowns: StockCountUnknown[];
  parts: Part[];
  currentUser: WorkshopUser;
  /** May link or dismiss (COUNT_STOCK, count open). */
  canResolve: boolean;
  hideStock: boolean;
  busy: boolean;
  /** Creates an article (MANAGE_PARTS), or null. */
  onCreatePart: ((data: PartCreate, barcode: string | null) => Promise<Part>) | null;
  onResolve: (unknownId: string, data: StockCountUnknownResolve) => Promise<void>;
};

/** Goods found that are not in the article register, and what became of
 * them. */
function StockCountUnknowns({ unknowns, parts, currentUser, canResolve, hideStock, busy, onCreatePart, onResolve }: Props) {
  const userDirectory = useUserDirectory();
  const [openId, setOpenId] = useState<string | null>(null);
  if (unknowns.length === 0) return null;
  const open = unknowns.filter((unknown) => !unknown.resolution).length;

  return (
    <div className="list-section">
      <h2>Okända varor ({unknowns.length})</h2>
      {open > 0 && <p className="part-picker-hint">{unknownsBlock(open)}</p>}
      <ul className="count-unknowns">
        {unknowns.map((unknown) => (
          <li key={unknown.id} className={unknown.resolution ? "resolved" : ""}>
            <div>
              <strong>{unknown.description}</strong>
              {unknown.code && <span className="part-picker-hint"> Kod {unknown.code}</span>}
              <div className="part-picker-hint">
                Antal {formatNumber(unknown.quantity)} på {unknown.location_code}, registrerad av{" "}
                {byUserLabel(unknown.user_id, currentUser, userDirectory)} {formatDateTime(unknown.created_at)}
              </div>
              {unknown.resolution && (
                <div className="part-picker-hint">
                  {unknown.resolution === "linked" ? "Kopplad till en artikel" : "Avfärdad"} av{" "}
                  {byUserLabel(unknown.resolved_by, currentUser, userDirectory)}
                  {unknown.resolution_comment ? `: ${unknown.resolution_comment}` : ""}
                </div>
              )}
            </div>
            {!unknown.resolution && canResolve && openId !== unknown.id && (
              <button type="button" onClick={() => setOpenId(unknown.id)} disabled={busy}>
                Hantera
              </button>
            )}
            {!unknown.resolution && !canResolve && <span className="count-badge warn">Ej hanterad</span>}
            {openId === unknown.id && !unknown.resolution && (
              <ResolveForm
                unknown={unknown}
                parts={parts}
                hideStock={hideStock}
                busy={busy}
                onCreatePart={onCreatePart}
                onCancel={() => setOpenId(null)}
                onResolve={async (data) => {
                  await onResolve(unknown.id, data);
                  setOpenId(null);
                }}
              />
            )}
          </li>
        ))}
      </ul>
    </div>
  );
}

type ResolveProps = {
  unknown: StockCountUnknown;
  parts: Part[];
  hideStock: boolean;
  busy: boolean;
  onCreatePart: Props["onCreatePart"];
  onCancel: () => void;
  onResolve: (data: StockCountUnknownResolve) => Promise<void>;
};

type Way = "link" | "create" | "dismiss";

// Three ways out for goods nobody knows: they are an article after all,
// they become one, or they do not belong in the stock (and why).
function ResolveForm({ unknown, parts, hideStock, busy, onCreatePart, onCancel, onResolve }: ResolveProps) {
  const [way, setWay] = useState<Way>("link");
  const [part, setPart] = useState<Part | null>(null);
  const [lotNumber, setLotNumber] = useState("");
  const [bestBefore, setBestBefore] = useState("");
  const [comment, setComment] = useState("");
  const [articleNumber, setArticleNumber] = useState(unknown.code ?? "");
  const [name, setName] = useState(unknown.description);
  const [unit, setUnit] = useState("st");
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");
  const tracking = trackingOf(part);
  const lotMissing = tracking !== "none" && lotNumber.trim() === "";
  const working = busy || creating;
  // The count gives the article its stock when it is approved.
  const request = partCreate(
    { ...EMPTY_DRAFT, name, unit, decimals: !Number.isInteger(unknown.quantity), locationId: unknown.location_id },
    articleNumber,
    "0",
  );
  const ready = way === "link" ? part !== null && !lotMissing : way === "create" ? request !== null : comment.trim() !== "";

  async function resolve(data: StockCountUnknownResolve) {
    await onResolve({ ...data, comment: comment.trim() || null });
  }

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!ready || working) return;
    setError("");
    setCreating(true);
    try {
      if (way === "dismiss") {
        await resolve({ resolution: "dismissed" });
      } else if (way === "create" && request && onCreatePart) {
        const created = await onCreatePart(request, unknown.code);
        // Should the link fail, the article exists: it is linked next time.
        setPart(created);
        setWay("link");
        await resolve({ resolution: "linked", part_id: created.id });
      } else if (part) {
        await resolve({
          resolution: "linked",
          part_id: part.id,
          lot_number: tracking === "none" ? null : lotNumber.trim(),
          best_before: tracking === "none" || !bestBefore ? null : bestBefore,
        });
      }
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte hantera varan."));
    } finally {
      setCreating(false);
    }
  }

  const ways: { id: Way; label: string; show: boolean }[] = [
    { id: "link", label: "Koppla till artikel", show: true },
    { id: "create", label: "Skapa ny artikel", show: onCreatePart !== null },
    { id: "dismiss", label: "Avfärda", show: true },
  ];

  return (
    <form className="count-subform" onSubmit={submit}>
      <div className="segmented" role="group" aria-label="Vad är varan?">
        {ways
          .filter((item) => item.show)
          .map((item) => (
            <button key={item.id} type="button" aria-pressed={way === item.id} onClick={() => setWay(item.id)} disabled={working}>
              {item.label}
            </button>
          ))}
      </div>
      <p className="part-picker-hint">
        {way === "link"
          ? `${formatNumber(unknown.quantity)} räknas på artikeln på ${unknown.location_code}.`
          : way === "create"
            ? `Artikeln skapas utan saldo och får ${formatNumber(unknown.quantity)} på ${unknown.location_code} när inventeringen godkänns.${unknown.code ? ` Koden ${unknown.code} sparas som streckkod.` : ""}`
            : "Varan räknas inte. Skriv varför, så att det går att förstå i efterhand."}
      </p>
      <div className="panel-form-grid">
        {way === "link" && (
          <div className="workshop-field">
            <span>Artikel</span>
            <PartPicker parts={parts} selectedPart={part} onSelect={setPart} hideStock={hideStock} disabled={working} />
          </div>
        )}
        {way === "link" && part && tracking !== "none" && (
          <label>
            {tracking === "serial" ? "Serienummer" : "Batchnummer"}
            <input
              className="panel-select"
              value={lotNumber}
              maxLength={100}
              onChange={(event) => setLotNumber(event.target.value)}
              disabled={working}
              required
            />
          </label>
        )}
        {way === "link" && part && tracking !== "none" && part.tracks_best_before && (
          <label>
            Bäst före (för en ny batch)
            <input
              className="panel-select"
              type="date"
              value={bestBefore}
              onChange={(event) => setBestBefore(event.target.value)}
              disabled={working}
            />
          </label>
        )}
        {way === "create" && (
          <>
            <label>
              Artikelnummer
              <input
                className="panel-select"
                value={articleNumber}
                maxLength={100}
                onChange={(event) => setArticleNumber(event.target.value)}
                disabled={working}
                required
              />
            </label>
            <label>
              Namn
              <input
                className="panel-select"
                value={name}
                maxLength={255}
                onChange={(event) => setName(event.target.value)}
                disabled={working}
                required
              />
            </label>
            <label>
              Enhet
              <select className="panel-select" value={unit} onChange={(event) => setUnit(event.target.value)} disabled={working}>
                {COMMON_UNITS.map((item) => (
                  <option key={item}>{item}</option>
                ))}
              </select>
            </label>
          </>
        )}
        <label>
          {way === "dismiss" ? "Orsak" : "Kommentar (valfri)"}
          <input
            className="panel-select"
            value={comment}
            maxLength={2000}
            placeholder={way === "dismiss" ? "T.ex. kundens egen vara" : undefined}
            onChange={(event) => setComment(event.target.value)}
            disabled={working}
            required={way === "dismiss"}
          />
        </label>
      </div>
      {error && <div className="document-error">{error}</div>}
      <div className="count-focus-actions">
        <button type="submit" className="button primary" disabled={working || !ready}>
          {working ? "Sparar..." : way === "link" ? "Koppla" : way === "create" ? "Skapa och koppla" : "Avfärda varan"}
        </button>
        <button type="button" className="button secondary" onClick={onCancel} disabled={working}>
          Avbryt
        </button>
      </div>
    </form>
  );
}

export default StockCountUnknowns;
