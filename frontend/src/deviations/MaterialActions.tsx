import { useState, type FormEvent } from "react";
import { PackagePlus } from "lucide-react";
import { ApiError } from "../api/errors";
import { useApiClient, useApiQuery } from "../api/query";
import LotPrompt, { type LotQuestion } from "../field/LotPrompt";
import type { StockPart } from "../shared/jobTypes";
import { isActive, locationLabel } from "../shared/locations";
import { trackingOf } from "../shared/lots";
import { parseQuantity, quantityProblem } from "../shared/quantities";
import type { LotLine, Part, StockLocation } from "../shared/types";
import PartPicker from "../warehouse/PartPicker";
import { DECISION_LABELS, type Deviation, type DeviationStatus, type MaterialDecision } from "./deviations";

export type Act = (run: () => Promise<unknown>, fallback: string, success?: string) => Promise<boolean>;

type Props = {
  deviation: Deviation;
  busy: boolean;
  // Runs a change, loads the page again and says how it went.
  act: Act;
};

const NOT_MISSING: MaterialDecision[] = ["not_used", "fixed_price", "agreement", "customer_supplied", "other_order", "rejected"];

// Material that seems to be missing on a finished order: put it there, or
// say why it is not to be there. Nothing is booked or charged until one of
// these is pressed.
function MaterialActions({ deviation, busy, act }: Props) {
  const [adding, setAdding] = useState(false);
  const { request } = useApiClient();
  const path = `/workshop/deviations/${deviation.id}`;

  const decide = (status: DeviationStatus, decision: MaterialDecision | null, success: string) =>
    void act(
      () => request(`${path}/status`, { method: "POST", body: JSON.stringify({ status, decision }) }),
      "Kunde inte spara beslutet.",
      success,
    );

  if (deviation.order_status !== "completed") {
    return <p className="job-note">Ordern är redan fakturerad. Rätta fakturan på ordern om materialet ska debiteras.</p>;
  }
  if (adding) return <AddMaterial deviation={deviation} busy={busy} act={act} onCancel={() => setAdding(false)} />;
  return (
    <div className="material-actions">
      <button type="button" className="button primary" disabled={busy} onClick={() => setAdding(true)}>
        <PackagePlus size={18} aria-hidden="true" /> Lägg till materialet
      </button>
      <div className="job-field">
        <select
          aria-label="Varför materialet inte ska läggas till"
          value=""
          disabled={busy}
          onChange={(event) => {
            const decision = event.target.value as MaterialDecision;
            decide(decision === "rejected" ? "dismissed" : "resolved", decision, "Beslutet är sparat. Ordern är inte ändrad.");
          }}
        >
          <option value="" disabled>
            Ska inte läggas till, därför att …
          </option>
          {NOT_MISSING.map((decision) => (
            <option key={decision} value={decision}>
              {DECISION_LABELS[decision]}
            </option>
          ))}
        </select>
      </div>
      {deviation.status === "open" && (
        <button type="button" className="button ghost" disabled={busy} onClick={() => decide("investigating", null, "Markerat som under utredning.")}>
          Utred vidare
        </button>
      )}
    </div>
  );
}

function AddMaterial({ deviation, busy, act, onCancel }: Props & { onCancel: () => void }) {
  const { request } = useApiClient();
  const parts = useApiQuery<Part[]>("/workshop/parts").data;
  const locations = (useApiQuery<StockLocation[]>("/workshop/locations").data ?? []).filter(isActive);
  const [partId, setPartId] = useState(deviation.part_id);
  const [amount, setAmount] = useState(deviation.quantity ? String(deviation.quantity).replace(".", ",") : "1");
  const [locationId, setLocationId] = useState("");
  const [charge, setCharge] = useState(true);
  const [question, setQuestion] = useState<LotQuestion | null>(null);
  const part = parts?.find((each) => each.id === partId) ?? null;
  const quantity = part ? parseQuantity(amount, part) : null;

  async function send(lots: LotLine[] | null, taken: number) {
    if (!part) return;
    const ask = (kind: LotQuestion["kind"]) =>
      setQuestion({ part: part as unknown as StockPart, quantity: taken, kind, locationId: locationId || null });
    if (lots === null && trackingOf(part) === "serial") {
      ask("serial");
      return;
    }
    await act(
      async () => {
        try {
          return await request(`/workshop/deviations/${deviation.id}/material`, {
            method: "POST",
            body: JSON.stringify({ part_id: part.id, quantity: taken, location_id: locationId || null, lots, charge }),
          });
        } catch (err) {
          if (lots === null && err instanceof ApiError && typeof err.detail === "string" && err.detail.startsWith("Give the batch number:")) {
            ask("batch");
          }
          throw err;
        }
      },
      "Kunde inte lägga till materialet.",
      charge ? "Materialet är tillagt på ordern och på underlaget." : "Materialet är tillagt på ordern för 0 kr.",
    );
  }

  if (question) {
    return (
      <LotPrompt
        question={question}
        apiRequest={request}
        busy={busy}
        onTake={(lots, taken) => void send(lots, taken)}
        onCancel={() => setQuestion(null)}
      />
    );
  }
  return (
    <form
      className="basis-edit add-material"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        if (!busy && quantity !== null) void send(null, quantity);
      }}
    >
      <PartPicker parts={parts ?? []} selectedPart={part} onSelect={(chosen) => setPartId(chosen?.id ?? null)} disabled={busy} />
      <div className="form-grid">
        <label className="job-field">
          <span>Antal{part ? ` (${part.unit})` : ""}</span>
          <input value={amount} inputMode="decimal" onChange={(event) => setAmount(event.target.value)} />
        </label>
        <label className="job-field">
          <span>Taget från</span>
          <select value={locationId} onChange={(event) => setLocationId(event.target.value)}>
            <option value="">Teknikerns servicebil, annars artikelns hylla</option>
            {locations.map((location) => (
              <option key={location.id} value={location.id}>
                {locationLabel(location)}
              </option>
            ))}
          </select>
        </label>
      </div>
      <label className="job-check">
        <input type="radio" name={`charge-${deviation.id}`} checked={charge} onChange={() => setCharge(true)} />
        Debitera kunden
      </label>
      <label className="job-check">
        <input type="radio" name={`charge-${deviation.id}`} checked={!charge} onChange={() => setCharge(false)} />
        Lägg till utan debitering (0 kr)
      </label>
      {part && quantityProblem(amount, part) && <p className="job-note warn">{quantityProblem(amount, part)}</p>}
      <p className="job-note">Lagersaldot minskar där materialet togs. En godkänd order granskas igen.</p>
      <div className="job-row wrap">
        <button type="submit" className="button primary" disabled={busy || !part || quantity === null}>
          Lägg till på ordern
        </button>
        <button type="button" className="button ghost" onClick={onCancel}>
          Avbryt
        </button>
      </div>
    </form>
  );
}

export default MaterialActions;
