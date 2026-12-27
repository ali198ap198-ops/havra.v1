import { useState, type FormEvent } from "react";
import { Check, Clock, PackageCheck, PackageOpen, Trash2 } from "lucide-react";
import { useApiQuery } from "../api/query";
import { parseMoney, withMarkup, moneyInput, formatPercent } from "../office/billingLogic";
import { BACKORDER_LABELS } from "../shared/jobLogic";
import { formatQuantity } from "../shared/quantities";
import type { Backorder, InvoiceHold, JobDetail, Prices, StockPart } from "../shared/jobTypes";
import PartAdder from "./PartAdder";

type Props = {
  detail: JobDetail;
  parts: StockPart[];
  // Orders parts home and says that a supplier's invoice is to come.
  mayAdd: boolean;
  // Ticks off a supplier's invoice, with what the customer pays for it.
  isOffice: boolean;
  busy: boolean;
  onOrderPart: (part: StockPart, quantity: number) => void;
  onCancelPart: (line: Backorder) => void;
  onHold: (supplier: string, note: string | null) => Promise<boolean>;
  onRelease: (hold: InvoiceHold, price: string | null) => Promise<boolean>;
};

// Parts ordered home for the job, and invoices from others (lego) that must
// come before the customer is invoiced.
function JobWaits({ detail, parts, mayAdd, isOffice, busy, onOrderPart, onCancelPart, onHold, onRelease }: Props) {
  const [adding, setAdding] = useState<"part" | "invoice" | null>(null);
  const [supplier, setSupplier] = useState("");
  const [note, setNote] = useState("");
  const [releasing, setReleasing] = useState<string | null>(null);
  const backorders = (detail.backorders ?? []).filter((line) => line.status !== "cancelled");
  const holds = detail.invoice_holds ?? [];
  const waiting = holds.some((hold) => !hold.released_at) || backorders.some((line) => line.status !== "received");
  if (!mayAdd && !waiting) return null;

  async function submitHold(event: FormEvent) {
    event.preventDefault();
    if (!supplier.trim() || busy) return;
    if (await onHold(supplier.trim(), note.trim() || null)) {
      setSupplier("");
      setNote("");
      setAdding(null);
    }
  }

  return (
    <section className="job-card job-waits">
      <h2>Orderlagt och lego</h2>
      {waiting && <p className="job-note warn">Ordern faktureras först när allt här har kommit.</p>}
      {(backorders.length > 0 || holds.length > 0) && (
        <ul className="wait-list">
          {backorders.map((line) => (
            <li key={line.id}>
              {line.status === "received" ? <PackageCheck size={18} aria-hidden="true" /> : <PackageOpen size={18} aria-hidden="true" />}
              <span className="wait-main">
                <strong>
                  {line.name} {formatQuantity(line.quantity, line.unit)}
                </strong>
                <small className="job-muted">
                  {[
                    line.article_number,
                    line.purchase_order_number && `inköp ${line.purchase_order_number}`,
                    line.status === "ordered" && line.expected_date && `väntas ${line.expected_date}`,
                    line.status !== "received" && line.received_quantity > 0 && `${formatQuantity(line.received_quantity, line.unit)} har kommit`,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </small>
              </span>
              <span className={`status-pill ${line.status === "received" ? "success" : line.status === "ordered" ? "info" : "warning"}`}>
                {BACKORDER_LABELS[line.status]}
              </span>
              {mayAdd && line.status !== "received" && (
                <button type="button" className="icon-button" aria-label={`Avbeställ ${line.name}`} disabled={busy} onClick={() => onCancelPart(line)}>
                  <Trash2 size={18} />
                </button>
              )}
            </li>
          ))}
          {holds.map((hold) => (
            <li key={hold.id}>
              {hold.released_at ? <Check size={18} aria-hidden="true" /> : <Clock size={18} aria-hidden="true" />}
              <span className="wait-main">
                <strong>Faktura från {hold.supplier}</strong>
                {hold.note && <small className="job-muted">{hold.note}</small>}
              </span>
              <span className={`status-pill ${hold.released_at ? "success" : "warning"}`}>{hold.released_at ? "Har kommit" : "Väntar"}</span>
              {isOffice && !hold.released_at && releasing !== hold.id && (
                <button type="button" className="button secondary" disabled={busy} onClick={() => setReleasing(hold.id)}>
                  Fakturan har kommit
                </button>
              )}
              {releasing === hold.id && (
                <ReleaseForm
                  busy={busy}
                  onCancel={() => setReleasing(null)}
                  onSave={async (price) => {
                    if (await onRelease(hold, price)) setReleasing(null);
                  }}
                />
              )}
            </li>
          ))}
        </ul>
      )}

      {mayAdd && adding === null && (
        <div className="job-row wrap">
          <button type="button" className="button secondary" onClick={() => setAdding("part")}>
            <PackageOpen size={18} aria-hidden="true" /> Beställ hem en del
          </button>
          <button type="button" className="button secondary" onClick={() => setAdding("invoice")}>
            <Clock size={18} aria-hidden="true" /> Vänta på legofaktura
          </button>
        </div>
      )}
      {mayAdd && adding === "part" && (
        <>
          <p className="job-note">Välj delen, så lägger inköparen den på nästa beställning. När den kommer hamnar den på ordern av sig själv.</p>
          <PartAdder
            parts={parts}
            busy={busy}
            placeholder="Vilken del ska beställas hem?"
            onPick={(part, quantity) => {
              setAdding(null);
              onOrderPart(part, quantity);
            }}
          />
          <button type="button" className="button ghost" onClick={() => setAdding(null)}>
            Avbryt
          </button>
        </>
      )}
      {mayAdd && adding === "invoice" && (
        <form className="job-form" onSubmit={(event) => void submitHold(event)}>
          <div className="job-row wrap">
            <label className="job-field grow">
              <span>Vem ska skicka fakturan?</span>
              <input value={supplier} maxLength={200} autoFocus onChange={(event) => setSupplier(event.target.value)} placeholder="T.ex. Enköpings Svets" />
            </label>
            <label className="job-field grow">
              <span>Vad gäller det? (valfritt)</span>
              <input value={note} maxLength={500} onChange={(event) => setNote(event.target.value)} placeholder="T.ex. svarvning av axel" />
            </label>
          </div>
          <div className="job-row">
            <button type="submit" className="button primary" disabled={busy || !supplier.trim()}>
              Håll inne fakturan
            </button>
            <button type="button" className="button ghost" onClick={() => setAdding(null)}>
              Avbryt
            </button>
          </div>
        </form>
      )}
    </section>
  );
}

// What the supplier charged and what the customer pays: the company's
// markup is added as a suggestion.
function ReleaseForm({ busy, onSave, onCancel }: { busy: boolean; onSave: (price: string | null) => Promise<void>; onCancel: () => void }) {
  const markup = useApiQuery<Prices>("/workshop/prices").data?.parts_markup_percent ?? null;
  const [cost, setCost] = useState("");
  const [price, setPrice] = useState<string | null>(null);
  const parsedCost = parseMoney(cost);
  const suggested = "value" in parsedCost && parsedCost.value !== null ? moneyInput(withMarkup(parsedCost.value, markup)) : "";
  const shown = price ?? suggested;
  const parsed = parseMoney(shown);
  const problem = "problem" in parsedCost ? parsedCost.problem : "problem" in parsed ? parsed.problem : "";

  return (
    <form
      className="basis-edit"
      onSubmit={(event) => {
        event.preventDefault();
        if (!busy && !problem && "value" in parsed) void onSave(parsed.value);
      }}
    >
      <div className="job-row wrap">
        <label className="job-field grow">
          <span>Vad kostade det er? (kr)</span>
          <input value={cost} inputMode="decimal" autoFocus onChange={(event) => setCost(event.target.value)} />
        </label>
        <label className="job-field grow">
          <span>Pris till kunden (kr)</span>
          <input value={shown} inputMode="decimal" onChange={(event) => setPrice(event.target.value)} />
        </label>
      </div>
      <p className="job-note">
        {Number(markup) > 0 ? `Priset räknas med ert påslag, ${formatPercent(markup ?? 0)}. ` : ""}
        Lämna tomt om inget ska läggas på kundens faktura.
      </p>
      {problem && <p className="job-note warn">{problem}</p>}
      <div className="job-row">
        <button type="submit" className="button primary" disabled={busy || problem !== ""}>
          Bocka av
        </button>
        <button type="button" className="button ghost" onClick={onCancel}>
          Avbryt
        </button>
      </div>
    </form>
  );
}

export default JobWaits;
