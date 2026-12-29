import { useMemo, useState, type FormEvent } from "react";
import CustomerPicker from "../shared/CustomerPicker";
import MachinePicker from "../shared/MachinePicker";
import { activeMachines } from "./registryLogic";
import type { Customer, Job, Machine } from "../shared/jobTypes";

type Props = {
  job: Job;
  // Leave out to hide the choice of machine.
  machines?: Machine[];
  customers?: Customer[];
  busy: boolean;
  onSave: (body: Record<string, string | null>) => Promise<boolean>;
};

// The office changes what the job is about, which machine it is for (until
// the job is completed) and, without a machine, which customer (until it is
// invoiced). Folded away: most visits only plan the job.
function OrderEditor({ job, machines, customers, busy, onSave }: Props) {
  const [description, setDescription] = useState(job.description ?? "");
  const [machineId, setMachineId] = useState(job.machine_id ?? "");
  const [reference, setReference] = useState(job.customer_reference ?? "");
  const [customerId, setCustomerId] = useState(job.customer_id ?? "");
  // An order without machine or customer cannot be invoiced: ask at once.
  const [open, setOpen] = useState(customers !== undefined && !job.machine_id && !job.customer_id);

  const body: Record<string, string | null> = {};
  const cleaned = description.trim() || null;
  if (cleaned !== job.description) body.description = cleaned;
  if ((reference.trim() || null) !== (job.customer_reference ?? null)) body.customer_reference = reference.trim() || null;
  if (machines && (machineId || null) !== job.machine_id) body.machine_id = machineId || null;
  // A machine brings its owner; without one the customer is chosen here.
  const picksCustomer = customers !== undefined && !(machines ? machineId : job.machine_id);
  if (picksCustomer && (customerId || null) !== (job.customer_id ?? null)) body.customer_id = customerId || null;
  const changed = Object.keys(body).length > 0;
  const choices = machines ? activeMachines(machines, customers ?? [], job.machine_id) : [];
  const customerById = useMemo(() => new Map((customers ?? []).map((c) => [c.id, c])), [customers]);

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!changed || busy) return;
    if (await onSave(body)) setOpen(false);
  }

  return (
    <details className="order-edit" open={open} onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Ändra uppdrag, er referens{machines ? ", maskin" : ""}{customers ? " eller kund" : ""}</summary>
      <form className="job-form" onSubmit={(event) => void submit(event)}>
        <label className="job-field">
          <span>Uppdrag</span>
          <textarea
            rows={3}
            value={description}
            maxLength={10_000}
            onChange={(event) => setDescription(event.target.value)}
            placeholder="Vad ska göras? T.ex. 500-timmarsservice, läcker hydraulolja."
          />
        </label>
        <label className="job-field">
          <span>Er referens</span>
          <input
            value={reference}
            maxLength={100}
            onChange={(event) => setReference(event.target.value)}
            placeholder="Kundens namn, rekvisition eller ordernummer"
          />
        </label>
        {machines && (
          <div className="job-field">
            <span>Maskin</span>
            <MachinePicker machines={choices} customerById={customerById} value={machineId} onChange={setMachineId} />
          </div>
        )}
        {picksCustomer && (
          <div className="job-field">
            <span>Kund</span>
            <CustomerPicker customers={customers} value={customerId} onChange={setCustomerId} />
            {!customerId && <p className="job-note warn">Ordern kan inte faktureras utan kund.</p>}
          </div>
        )}
        <div className="job-row">
          <button type="submit" className="button primary" disabled={busy || !changed}>
            Spara
          </button>
          {changed && (
            <button
              type="button"
              className="button ghost"
              onClick={() => {
                setDescription(job.description ?? "");
                setMachineId(job.machine_id ?? "");
                setReference(job.customer_reference ?? "");
                setCustomerId(job.customer_id ?? "");
              }}
            >
              Ångra
            </button>
          )}
        </div>
      </form>
    </details>
  );
}

export default OrderEditor;
