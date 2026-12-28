import { useState, type FormEvent } from "react";
import { formatClock } from "../shared/jobLogic";
import type { WorkSession } from "../shared/jobTypes";
import ReasonField from "../shared/ReasonField";
import { sessionChange, timeInput, type SessionTimes } from "../shared/sessionTimes";

// Saves the times. Answers with the text to show when they run into another
// of the person's sessions, which then can be moved along with this one.
export type AdjustSession = (
  session: WorkSession,
  times: SessionTimes & { reason: string },
  moveOthers: boolean,
) => Promise<{ saved: boolean; runsInto?: string }>;

type Props = {
  session: WorkSession;
  busy: boolean;
  onAdjust: AdjustSession;
  onClose: () => void;
};

// The form under a work session: when it started and stopped, and why it is
// corrected.
function SessionEditor({ session, busy, onAdjust, onClose }: Props) {
  const [start, setStart] = useState(() => timeInput(session.started_at));
  const [stop, setStop] = useState(() => timeInput(session.ended_at));
  const [now, setNow] = useState(() => Date.now());
  const [runsInto, setRunsInto] = useState("");
  const [reason, setReason] = useState("");
  const running = session.ended_at === null;
  const change = sessionChange(session, start, stop, now);
  const problem = "problem" in change ? change.problem : "";
  const body = "problem" in change ? null : change.body;
  const latest = timeInput(new Date(now).toISOString());

  async function save(moveOthers: boolean) {
    if (!body || busy || !reason.trim()) return;
    const result = await onAdjust(session, { ...body, reason: reason.trim() }, moveOthers);
    if (result.saved) onClose();
    else setRunsInto(result.runsInto ?? "");
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    void save(false);
  }

  const edit = (set: (value: string) => void) => (value: string) => {
    set(value);
    setNow(Date.now());
    setRunsInto("");
  };

  return (
    <form className="basis-edit" onSubmit={submit}>
      <div className="job-row wrap">
        <label className="job-field grow">
          <span>Började</span>
          <input type="datetime-local" value={start} max={latest} onChange={(event) => edit(setStart)(event.target.value)} />
        </label>
        {!running && (
          <label className="job-field grow">
            <span>Slutade</span>
            <input type="datetime-local" value={stop} max={latest} onChange={(event) => edit(setStop)(event.target.value)} />
          </label>
        )}
      </div>
      {running && <p className="job-note">Klockan går. Pausa först om du vill ändra när passet slutade.</p>}
      {problem && <p className="job-note warn">{problem}</p>}
      {body && "seconds" in change && <p className="job-note">Passet blir {formatClock(change.seconds)}.</p>}
      {body && <ReasonField value={reason} onChange={setReason} />}
      {runsInto && (
        <p className="job-note warn" role="alert">
          {runsInto}
        </p>
      )}
      <div className="job-row wrap">
        {runsInto ? (
          <button type="button" className="button primary" disabled={busy || !body || !reason.trim()} onClick={() => void save(true)}>
            Flytta det passet också
          </button>
        ) : (
          <button type="submit" className="button primary" disabled={busy || !body || !reason.trim()}>
            Spara
          </button>
        )}
        <button type="button" className="button ghost" onClick={onClose}>
          Avbryt
        </button>
      </div>
    </form>
  );
}

export default SessionEditor;
