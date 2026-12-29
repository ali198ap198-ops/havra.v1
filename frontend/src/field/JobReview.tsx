import { useState, type FormEvent } from "react";
import { AlertTriangle, Check, CornerUpLeft, Undo2 } from "lucide-react";
import WarningList from "../deviations/WarningList";
import type { Act } from "../deviations/MaterialActions";
import type { BillingCheck } from "../office/useBillingCheck";
import { REVIEW_LABELS, formatMoney, type JobStage } from "../shared/jobLogic";
import type { JobDetail } from "../shared/jobTypes";
import type { WorkshopUser } from "../shared/types";
import { formatDateTime, userLabel, type UserDirectory } from "../shared/utils";

type Props = {
  detail: JobDetail;
  stage: JobStage;
  isOffice: boolean;
  busy: boolean;
  currentUser: WorkshopUser;
  directory: UserDirectory;
  // What the backend found that may make the invoice wrong.
  check: BillingCheck;
  // Runs a change, reloads the job and shows the outcome.
  act: Act;
  // The warnings that ask for it are confirmed.
  onApprove: (confirmed: boolean) => Promise<boolean>;
  onWithdraw: () => Promise<boolean>;
  onReturn: (comment: string) => Promise<boolean>;
};

// Between the technician and the invoice: the office approves the order or
// asks for what is missing. The history says who did what, and why.
function JobReview({ detail, stage, isOffice, busy, currentUser, directory, check, act, onApprove, onWithdraw, onReturn }: Props) {
  const [asking, setAsking] = useState(false);
  const [comment, setComment] = useState("");
  // The warnings confirmed, as text: new warnings are confirmed again.
  const [confirmed, setConfirmed] = useState("");
  const reviews = detail.reviews ?? [];
  const mayReview = isOffice && (stage === "review" || stage === "approved");
  if (!mayReview && reviews.length === 0) return null;
  const stops = check.warnings.filter((each) => each.level === "stop");
  const toConfirm = check.warnings.filter((each) => each.level === "confirm");
  const confirmKey = toConfirm.map((each) => each.text).join("\n");
  const isConfirmed = confirmKey === "" || confirmed === confirmKey;
  const total = detail.basis?.total_amount;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !comment.trim()) return;
    if (await onReturn(comment.trim())) {
      setComment("");
      setAsking(false);
    }
  }

  return (
    <section className="job-card review-card">
      <h2>{stage === "review" ? "Granskning" : "Granskning och historik"}</h2>
      {stage === "review" && (
        <p className="job-note">
          {isOffice
            ? "Stämmer tid, artiklar, resor och text? Godkänn ordern, eller be teknikern komplettera."
            : "Ordern ligger hos kontoret. Du får tillbaka den om något behöver kompletteras."}
        </p>
      )}
      {mayReview && stage === "review" && stops.length > 0 && (
        <div className="job-note warn billing-check review-stop" role="alert">
          <strong>
            <AlertTriangle size={16} aria-hidden="true" /> Måste rättas först
          </strong>
          <ul>
            {stops.map((each) => (
              <li key={each.text}>{each.text}</li>
            ))}
          </ul>
        </div>
      )}
      {mayReview && stage === "review" && toConfirm.length > 0 && (
        <div className="job-note warn billing-check review-confirm">
          <strong>
            <AlertTriangle size={16} aria-hidden="true" /> Stämmer det här?
          </strong>
          <WarningList warnings={toConfirm} busy={busy} act={act} />
          <label className="job-check">
            <input type="checkbox" checked={isConfirmed} onChange={(event) => setConfirmed(event.target.checked ? confirmKey : "")} />
            Jag har kontrollerat det här och det stämmer
          </label>
        </div>
      )}
      {stage === "approved" && isOffice && detail.basis?.locked_at && (
        <p className="job-note">
          Priserna är låsta sedan godkännandet. Ändras något på ordern försvinner godkännandet och ordern granskas igen.
        </p>
      )}
      {mayReview && !asking && (
        <div className="job-actions">
          {stage === "review" && (
            <button
              type="button"
              className="button primary"
              disabled={busy || !check.checked || stops.length > 0 || !isConfirmed}
              onClick={() => void onApprove(toConfirm.length > 0)}
            >
              <Check size={18} aria-hidden="true" /> Godkänn för fakturering
              {total ? ` (${formatMoney(total)})` : ""}
            </button>
          )}
          {stage === "approved" && (
            <button type="button" className="button secondary" disabled={busy} onClick={() => void onWithdraw()}>
              <Undo2 size={18} aria-hidden="true" /> Ta tillbaka godkännandet
            </button>
          )}
          <button type="button" className="button secondary" disabled={busy} onClick={() => setAsking(true)}>
            <CornerUpLeft size={18} aria-hidden="true" /> Begär komplettering
          </button>
        </div>
      )}
      {mayReview && asking && (
        <form className="basis-edit" onSubmit={(event) => void submit(event)}>
          <label className="job-field">
            <span>Vad behöver teknikern komplettera?</span>
            <textarea
              rows={3}
              value={comment}
              maxLength={2000}
              autoFocus
              placeholder="T.ex. foto på typskylten saknas och skriv vilket oljefilter som byttes."
              onChange={(event) => setComment(event.target.value)}
            />
          </label>
          <div className="job-row wrap">
            <button type="submit" className="button primary" disabled={busy || !comment.trim()}>
              Skicka tillbaka till teknikern
            </button>
            <button type="button" className="button ghost" onClick={() => setAsking(false)}>
              Avbryt
            </button>
          </div>
        </form>
      )}
      {reviews.length > 0 && (
        <ol className="review-log">
          {reviews.map((each) => (
            <li key={each.id} className={each.kind}>
              <strong>{REVIEW_LABELS[each.kind]}</strong>
              {each.comment && <p>{each.comment}</p>}
              <small className="job-muted">
                {userLabel(each.user_id, currentUser, directory)} · {formatDateTime(each.created_at)}
              </small>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

export default JobReview;
