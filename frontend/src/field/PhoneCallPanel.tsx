import { useState } from "react";
import { PhoneOff } from "lucide-react";
import { useApiQuery } from "../api/query";
import type { Customer, Job, Prices } from "../shared/jobTypes";
import CustomerFinder from "./CustomerFinder";

type Props = {
  job: Job;
  customer: Customer | null;
  busy: boolean;
  onCustomer: (customer: Customer) => Promise<boolean>;
  // Ends the call; `resume` starts the job that was paused for it.
  onEnd: (resume: Job | null) => void;
};

// The order of a call from a customer: who it is, and the one press that
// ends it and goes on with the job in hand before.
function PhoneCallPanel({ job, customer, busy, onCustomer, onEnd }: Props) {
  const [changing, setChanging] = useState(false);
  const customers = useApiQuery<Customer[]>("/workshop/customers").data ?? [];
  const jobs = useApiQuery<Job[]>("/workshop/work-orders").data ?? [];
  const free = useApiQuery<Prices>("/workshop/prices").data?.free_support_minutes ?? 0;
  const interrupted = jobs.find((each) => each.id === job.interrupted_order_id && (each.status === "paused" || each.status === "in_progress")) ?? null;
  const finding = !customer || changing;

  return (
    <section className="job-card">
      <div className="job-row spread">
        <h2>Samtal</h2>
        {customer && !changing && (
          <button type="button" className="link-button" onClick={() => setChanging(true)}>
            Byt kund
          </button>
        )}
      </div>
      {free > 0 && <p className="job-note">Högst {free} minuter: ingen faktura. Längre samtal faktureras per påbörjad kvart.</p>}
      {finding && (
        <CustomerFinder
          customers={customers}
          busy={busy}
          onPick={(picked) => void onCustomer(picked).then((saved) => saved && setChanging(false))}
        />
      )}
      <div className="job-row wrap">
        {interrupted && (
          <button type="button" className="button primary" disabled={busy} onClick={() => onEnd(interrupted)}>
            <PhoneOff size={18} aria-hidden="true" /> Lägg på och fortsätt med {interrupted.order_number}
          </button>
        )}
        <button type="button" className={`button ${interrupted ? "secondary" : "primary"}`} disabled={busy} onClick={() => onEnd(null)}>
          <PhoneOff size={18} aria-hidden="true" /> Avsluta samtalet
        </button>
      </div>
    </section>
  );
}

export default PhoneCallPanel;
