import { useState, type FormEvent } from "react";
import { Check, CornerUpLeft } from "lucide-react";
import { REVIEW_LABELS, type JobStage } from "../shared/jobLogic";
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
  onApprove: () => Promise<boolean>;
  onReturn: (comment: string) => Promise<boolean>;
};

// Between the technician and the invoice: the office approves the order or
// asks for what is missing. The history says who did what, and why.
function JobReview({ detail, stage, isOffice, busy, currentUser, directory, onApprove, onReturn }: Props) {
  const [asking, setAsking] = useState(false);
  const [comment, setComment] = useState("");
  const reviews = detail.reviews ?? [];
  const mayReview = isOffice && (stage === "review" || stage === "approved");
  if (!mayReview && reviews.length === 0) return null;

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
      {mayReview && !asking && (
        <div className="job-actions">
          {stage === "review" && (
            <button type="button" className="button primary" disabled={busy} onClick={() => void onApprove()}>
              <Check size={18} aria-hidden="true" /> Godkänn för fakturering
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
