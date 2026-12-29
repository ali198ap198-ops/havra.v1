import { useState } from "react";
import { AlertTriangle, Send } from "lucide-react";
import { billableHours, forgottenClock, forgottenClockText, formatClock, formatHours, missingBeforeSubmit } from "../shared/jobLogic";
import type { JobDetail } from "../shared/jobTypes";

type Props = {
  detail: JobDetail;
  // Seconds on the clock now.
  seconds: number;
  // The text as typed, also when it is not saved yet.
  workText: string;
  queuedPhotos: number;
  busy: boolean;
  onSubmit: () => Promise<boolean>;
};

const count = (number: number, one: string, many: string) => (number === 1 ? `1 ${one}` : `${number} ${many}`);

// Klar: first what the order holds and what may be missing, then the press
// that sends it to the office for review.
function SubmitJob({ detail, seconds, workText, queuedPhotos, busy, onSubmit }: Props) {
  const [checking, setChecking] = useState(false);
  if (!checking) {
    return (
      <button type="button" className="button primary huge" disabled={busy} onClick={() => setChecking(true)}>
        Klar – granska och skicka
      </button>
    );
  }
  const missing = missingBeforeSubmit(detail, seconds, workText, queuedPhotos);
  const longest = forgottenClock(detail.sessions, seconds - detail.work_order.worked_seconds);
  if (longest !== null) {
    missing.unshift(`${forgottenClockText(longest)} Glömdes den på? Rätta tiden under Arbetspass först.`);
  }
  return (
    <section className="job-card submit-card" aria-label="Kontrollera innan du skickar">
      <h2>Kontrollera innan du skickar</h2>
      <dl className="submit-facts">
        <dt>Arbetstid</dt>
        <dd>
          {formatClock(seconds)} <small>({formatHours(billableHours(seconds))} debiteras)</small>
        </dd>
        <dt>Artiklar</dt>
        <dd>{count(detail.lines.length, "artikel", "artiklar")}</dd>
        <dt>Restid och resor</dt>
        <dd>{detail.charges.length === 0 ? "Inga" : count(detail.charges.length, "rad", "rader")}</dd>
        <dt>Foton</dt>
        <dd>{detail.photos.length + queuedPhotos}</dd>
        <dt>Utfört arbete</dt>
        <dd>{workText.trim() || "–"}</dd>
      </dl>
      {missing.length > 0 && (
        <div className="submit-missing">
          <strong>
            <AlertTriangle size={16} aria-hidden="true" /> Saknas något?
          </strong>
          <ul>
            {missing.map((text) => (
              <li key={text}>{text}</li>
            ))}
          </ul>
        </div>
      )}
      <button
        type="button"
        className="button primary huge"
        disabled={busy}
        onClick={() => {
          void onSubmit().then((sent) => {
            if (!sent) setChecking(false);
          });
        }}
      >
        <Send size={20} aria-hidden="true" /> {missing.length > 0 ? "Skicka ändå till kontoret" : "Skicka till kontoret"}
      </button>
      <button type="button" className="button ghost" onClick={() => setChecking(false)}>
        Tillbaka till ordern
      </button>
    </section>
  );
}

export default SubmitJob;
