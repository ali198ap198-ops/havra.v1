import { useState, type FormEvent } from "react";
import { moneyInput, parseMoney } from "../office/billingLogic";
import type { InvoiceHold } from "../shared/jobTypes";
import type { UserDirectory } from "../shared/utils";

export type HoldFields = {
  supplier: string;
  note: string | null;
  expected_amount: string | null;
  expected_date: string | null;
  responsible_id: string | null;
};

type Props = {
  // The one to change; leave out for a new one.
  hold?: InvoiceHold;
  // The office also says what the invoice is expected to be on, when it is
  // to come and who follows it up.
  isOffice: boolean;
  people: UserDirectory;
  busy: boolean;
  onSave: (fields: HoldFields) => Promise<void>;
  onCancel: () => void;
};

// A supplier's invoice (lego) that must come before the customer's is made.
function HoldForm({ hold, isOffice, people, busy, onSave, onCancel }: Props) {
  const [supplier, setSupplier] = useState(hold?.supplier ?? "");
  const [note, setNote] = useState(hold?.note ?? "");
  const [amount, setAmount] = useState(moneyInput(hold?.expected_amount ?? null));
  const [date, setDate] = useState(hold?.expected_date ?? "");
  const [responsible, setResponsible] = useState(hold?.responsible_id ?? "");
  const parsed = parseMoney(amount);
  const problem = "problem" in parsed ? parsed.problem : "";

  function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !supplier.trim() || !("value" in parsed)) return;
    void onSave({
      supplier: supplier.trim(),
      note: note.trim() || null,
      expected_amount: parsed.value,
      expected_date: date || null,
      responsible_id: responsible || null,
    });
  }

  return (
    <form className="basis-edit" onSubmit={submit}>
      <div className="job-row wrap">
        {!hold && (
          <label className="job-field grow">
            <span>Vem ska skicka fakturan?</span>
            <input value={supplier} maxLength={200} autoFocus onChange={(event) => setSupplier(event.target.value)} placeholder="T.ex. Enköpings Svets" />
          </label>
        )}
        <label className="job-field grow">
          <span>Vad gäller det? (valfritt)</span>
          <input value={note} maxLength={500} onChange={(event) => setNote(event.target.value)} placeholder="T.ex. svarvning av axel" />
        </label>
      </div>
      {isOffice && (
        <div className="job-row wrap">
          <label className="job-field grow">
            <span>Väntat belopp exkl. moms (kr)</span>
            <input value={amount} inputMode="decimal" aria-invalid={problem !== ""} onChange={(event) => setAmount(event.target.value)} />
          </label>
          <label className="job-field grow">
            <span>Väntas senast</span>
            <input type="date" value={date} onChange={(event) => setDate(event.target.value)} />
          </label>
          <label className="job-field grow">
            <span>Följs upp av</span>
            <select value={responsible} onChange={(event) => setResponsible(event.target.value)}>
              <option value="">Ingen vald</option>
              {[...people].map(([id, name]) => (
                <option key={id} value={id}>
                  {name}
                </option>
              ))}
            </select>
          </label>
        </div>
      )}
      {problem && <p className="job-note warn">{problem}</p>}
      <div className="job-row wrap">
        <button type="submit" className="button primary" disabled={busy || !supplier.trim() || problem !== ""}>
          {hold ? "Spara" : "Håll inne fakturan"}
        </button>
        <button type="button" className="button ghost" onClick={onCancel}>
          Avbryt
        </button>
      </div>
    </form>
  );
}

export default HoldForm;
