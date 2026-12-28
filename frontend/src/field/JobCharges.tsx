import { useState, type FormEvent } from "react";
import { Plus, Trash2, Truck } from "lucide-react";
import { userLabel, type UserDirectory } from "../shared/utils";
import type { WorkshopUser } from "../shared/types";
import {
  CHARGE_KINDS,
  CHARGE_LABELS,
  CHARGE_UNITS,
  formatCharge,
  formatMoney,
  parseChargeQuantity,
} from "../shared/jobLogic";
import { decimalInput, parseKm } from "../office/billingLogic";
import type { ChargeKind, JobCharge } from "../shared/jobTypes";

type Props = {
  charges: JobCharge[];
  // Rows added on the phone that the server has not got yet.
  pendingIds?: Set<string>;
  mayAdd: boolean;
  // The office removes anyone's row; others their own.
  mayRemoveAny: boolean;
  showsPrices: boolean;
  busy: boolean;
  currentUser: WorkshopUser;
  directory: UserDirectory;
  onAdd: (kind: ChargeKind, quantity: number, note: string | null) => Promise<boolean>;
  onRemove: (charge: JobCharge) => void;
  // Kilometres one way to the customer, when known.
  distanceKm: string | null;
  // A trip with the service van today; the server charges the fixed fee
  // once a day or the mileage, by the distance.
  onTrip: (km: string) => Promise<boolean>;
};

const PLACEHOLDERS: Record<ChargeKind, string> = { travel_time: "t.ex. 1,5", callout: "1", mileage: "t.ex. 84", external: "1" };

// Travel time, call-outs and mileage, each its own row on the invoice basis.
function JobCharges({ charges, pendingIds, mayAdd, mayRemoveAny, showsPrices, busy, currentUser, directory, onAdd, onRemove, distanceKm, onTrip }: Props) {
  const [kind, setKind] = useState<ChargeKind>("travel_time");
  const [quantity, setQuantity] = useState("");
  const [note, setNote] = useState("");
  // The form is folded away until it is needed: most jobs have no travel.
  const [open, setOpen] = useState(false);
  const [askKm, setAskKm] = useState(false);
  const [km, setKm] = useState("");
  const parsedKm = parseKm(km);
  const kmReady = "value" in parsedKm && Number(parsedKm.value) > 0;

  async function submitTrip(event: FormEvent) {
    event.preventDefault();
    if (busy || !("value" in parsedKm) || parsedKm.value === null) return;
    if (await onTrip(parsedKm.value)) setAskKm(false);
  }

  const parsed = parseChargeQuantity(kind, quantity);
  const problem = quantity.trim() && "problem" in parsed ? parsed.problem : "";

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!("quantity" in parsed) || busy) return;
    if (await onAdd(kind, parsed.quantity, note.trim() || null)) {
      setQuantity("");
      setNote("");
      setOpen(false);
    }
  }

  const heading = charges.some((charge) => charge.kind === "external") ? "Restid, resor och lego" : "Restid och resor";
  if (!mayAdd && charges.length === 0) return null;
  return (
    <section className="job-card">
      <h2>{heading}</h2>
      {charges.length > 0 && (
        <ul className="charges">
          {charges.map((charge) => (
            <li key={charge.id}>
              <span>
                <strong>{CHARGE_LABELS[charge.kind]}</strong> {formatCharge(charge.kind, charge.quantity)}
                {charge.trip_date && <small className="job-muted"> · {charge.trip_date}</small>}
                {charge.note && <small className="job-muted"> · {charge.note}</small>}
                <small className="job-muted"> · {userLabel(charge.user_id, currentUser, directory)}</small>
              </span>
              <span className="charge-amount">
                {pendingIds?.has(charge.id) ? (
                  <span className="pending-tag">Väntar på täckning</span>
                ) : charge.amount !== null ? (
                  formatMoney(charge.amount)
                ) : (
                  showsPrices && <small className="job-muted">Pris saknas</small>
                )}
              </span>
              {mayAdd && !pendingIds?.has(charge.id) && (mayRemoveAny || charge.user_id === currentUser.id) && (
                <button
                  type="button"
                  className="icon-button"
                  aria-label={`Ta bort ${CHARGE_LABELS[charge.kind].toLowerCase()} ${formatCharge(charge.kind, charge.quantity)}`}
                  disabled={busy}
                  onClick={() => onRemove(charge)}
                >
                  <Trash2 size={18} />
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
      {mayAdd && !open && !askKm && (
        <div className="job-row wrap">
          <button
            type="button"
            className="button secondary"
            disabled={busy}
            onClick={() => {
              if (distanceKm) void onTrip(distanceKm);
              else {
                setKm("");
                setAskKm(true);
              }
            }}
          >
            <Truck size={18} aria-hidden="true" /> Servicebil{distanceKm ? ` (${decimalInput(distanceKm)} km bort)` : ""}
          </button>
          <button type="button" className="button secondary" onClick={() => setOpen(true)}>
            <Plus size={18} aria-hidden="true" /> Lägg till restid eller resa
          </button>
          {distanceKm && (
            <button
              type="button"
              className="link-button"
              onClick={() => {
                setKm(decimalInput(distanceKm));
                setAskKm(true);
              }}
            >
              Annat avstånd
            </button>
          )}
        </div>
      )}
      {mayAdd && askKm && (
        <form className="charge-form" onSubmit={(event) => void submitTrip(event)}>
          <label className="job-field">
            <span>Hur långt är det till kunden? (km, enkel väg)</span>
            <input value={km} inputMode="decimal" autoFocus placeholder="t.ex. 35" onChange={(event) => setKm(event.target.value)} />
          </label>
          {"problem" in parsedKm && <p className="job-note warn">{parsedKm.problem}</p>}
          <div className="job-row">
            <button type="submit" className="button secondary" disabled={busy || !kmReady}>
              Lägg till servicebil
            </button>
            <button type="button" className="button ghost" onClick={() => setAskKm(false)}>
              Avbryt
            </button>
          </div>
        </form>
      )}
      {mayAdd && open && (
        <form className="charge-form" onSubmit={(event) => void submit(event)}>
          <div className="segmented" role="radiogroup" aria-label="Typ">
            {CHARGE_KINDS.map((option) => (
              <label key={option} className={kind === option ? "selected" : ""}>
                <input
                  type="radio"
                  name="charge-kind"
                  value={option}
                  checked={kind === option}
                  onChange={() => setKind(option)}
                />
                {CHARGE_LABELS[option]}
              </label>
            ))}
          </div>
          <div className="job-row">
            <label className="job-field grow">
              <span>Antal ({CHARGE_UNITS[kind]})</span>
              <input
                value={quantity}
                inputMode="decimal"
                placeholder={PLACEHOLDERS[kind]}
                aria-invalid={problem !== ""}
                onChange={(event) => setQuantity(event.target.value)}
              />
            </label>
            <label className="job-field grow">
              <span>Notering (valfri)</span>
              <input value={note} maxLength={500} onChange={(event) => setNote(event.target.value)} placeholder="t.ex. Enköping t/r" />
            </label>
          </div>
          {problem && <p className="job-note warn">{problem}</p>}
          <div className="job-row">
            <button type="submit" className="button secondary" disabled={busy || !("quantity" in parsed)}>
              Lägg till {CHARGE_LABELS[kind].toLowerCase()}
            </button>
            <button type="button" className="button ghost" onClick={() => setOpen(false)}>
              Avbryt
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

export default JobCharges;
