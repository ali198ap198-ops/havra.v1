import { useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { ChevronLeft, PhoneCall } from "lucide-react";
import { useApiClient, useApiQuery } from "../api/query";
import { PATHS, myJobPath } from "../app/navigation";
import { workshopErrorMessage } from "../shared/messages";
import { phoneNumbers } from "../shared/phone";
import type { Customer, Job, Prices } from "../shared/jobTypes";
import CustomerFinder from "./CustomerFinder";

// "Kunden ringer": pick who it is and the call's clock starts; the job in
// hand is paused by the server. /samtal?nummer=0701234567 opens the page
// with the number filled in, for a switchboard or a phone's automation.
function PhoneCallPage() {
  const client = useApiClient();
  const navigate = useNavigate();
  const number = useSearchParams()[0].get("nummer") ?? "";
  const customers = useApiQuery<Customer[]>("/workshop/customers");
  const free = useApiQuery<Prices>("/workshop/prices").data?.free_support_minutes;
  const [text, setText] = useState(number);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function start(customer: Customer | null) {
    setBusy(true);
    setError("");
    try {
      const phone = phoneNumbers(text).length > 0 ? text.trim().slice(0, 50) : (customer?.phone ?? null);
      const job = (await client.request("/workshop/phone-calls", {
        method: "POST",
        body: JSON.stringify({ customer_id: customer?.id ?? null, phone }),
      })) as Job;
      navigate(myJobPath(job.id), { replace: true });
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte starta samtalet."));
      setBusy(false);
    }
  }

  return (
    <div className="job-page">
      <button type="button" className="button ghost back" onClick={() => navigate(PATHS.myJobs)}>
        <ChevronLeft size={18} /> Mina jobb
      </button>
      <h1>Kunden ringer</h1>
      <section className="job-card">
        <p className="job-note">
          Välj vem som ringer. Klockan på jobbet du håller på med pausas och samtalet får en egen klocka.
          {free ? ` Samtal på högst ${free} minuter faktureras inte.` : ""}
        </p>
        {customers.loading ? (
          <p className="job-note">Hämtar kunder...</p>
        ) : (
          <CustomerFinder
            key={number}
            customers={customers.data ?? []}
            initial={number}
            busy={busy}
            onPick={(customer) => void start(customer)}
            onText={setText}
          />
        )}
        <button type="button" className="button secondary" disabled={busy} onClick={() => void start(null)}>
          <PhoneCall size={18} aria-hidden="true" /> Starta nu, välj kund sen
        </button>
        {error && <p className="job-error">{error}</p>}
      </section>
    </div>
  );
}

export default PhoneCallPage;
