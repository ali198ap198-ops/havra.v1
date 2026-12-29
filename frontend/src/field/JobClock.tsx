import { useState } from "react";
import { AlertTriangle, Pause, Pencil, Play } from "lucide-react";
import { byUserLabel, userLabel, type UserDirectory } from "../shared/utils";
import type { WorkshopUser } from "../shared/types";
import { billableHours, forgottenClock, forgottenClockText, formatClock, formatHours } from "../shared/jobLogic";
import type { Job, WorkSession } from "../shared/jobTypes";
import SessionEditor, { type AdjustSession } from "./SessionEditor";

type Props = {
  job: Job;
  sessions: WorkSession[];
  // Seconds worked up to now, the running session included.
  seconds: number;
  closed: boolean;
  mayWork: boolean;
  // The office stops a clock somebody else forgot.
  mayStop: boolean;
  busy: boolean;
  currentUser: WorkshopUser;
  directory: UserDirectory;
  // Which sessions may be corrected, and how they are saved.
  mayAdjust: (session: WorkSession) => boolean;
  onAdjust: AdjustSession;
  onStart: () => void;
  onPause: () => void;
};

const time = (iso: string) => new Date(iso).toLocaleTimeString("sv-SE", { hour: "2-digit", minute: "2-digit" });
const day = (iso: string) => new Date(iso).toLocaleDateString("sv-SE", { weekday: "short", day: "numeric", month: "short" });

function span(start: string, end: string | null) {
  const days = end && day(end) !== day(start) ? ` (${day(end)})` : "";
  return `${day(start)} ${time(start)}–${end ? time(end) : "pågår"}${days}`;
}

// The clock runs only after Påbörja. Every stretch of work from Påbörja
// (or Fortsätt) to Pausa or Klar is a session of its own, so a job paused
// over several days adds up exactly.
function JobClock({
  job, sessions, seconds, closed, mayWork, mayStop, busy, currentUser, directory, mayAdjust, onAdjust, onStart, onPause,
}: Props) {
  const [editing, setEditing] = useState<string | null>(null);
  const running = Boolean(job.timer_started_at);
  const longest = closed ? null : forgottenClock(sessions, running ? seconds - job.worked_seconds : 0);
  return (
    <section className="job-card clock-card">
      <div className="clock-main">
        <div>
          <div className="job-muted">Arbetstid</div>
          <div className={`clock ${running ? "running" : ""}`}>{formatClock(seconds)}</div>
          <div className="job-muted">
            {closed
              ? `${formatHours(job.billed_hours)} debiteras`
              : `Debiteras ${formatHours(billableHours(seconds))} (per påbörjad kvart)`}
          </div>
        </div>
        {(mayWork || (mayStop && running)) &&
          (running ? (
            <button type="button" className="button secondary big-round" disabled={busy} onClick={onPause}>
              <Pause size={22} /> Pausa
            </button>
          ) : (
            <button type="button" className="button primary big-round" disabled={busy} onClick={onStart}>
              <Play size={22} /> {sessions.length > 0 ? "Fortsätt" : "Påbörja"}
            </button>
          ))}
      </div>
      {longest !== null && (
        <p className="job-note warn" role="alert">
          <AlertTriangle size={16} aria-hidden="true" /> {forgottenClockText(longest)} Glömdes den på?{" "}
          {running ? "Pausa och rätta" : "Rätta"} tiden under Arbetspass, annars blir fakturan för hög.
        </p>
      )}
      {!running && sessions.length === 0 && mayWork && (
        <p className="job-note">Klockan startar när du trycker på Påbörja. Har du en annan klocka igång pausas den.</p>
      )}
      {sessions.length > 0 && (
        <details className="sessions">
          <summary>Arbetspass ({sessions.length})</summary>
          <ul>
            {sessions.map((session) => (
              <li key={session.id}>
                <div className="session-line">
                  <span>{session.started_at ? span(session.started_at, session.ended_at) : "Tid före arbetspass"}</span>
                  <span className="job-muted">
                    {formatClock(session.seconds)}
                    {session.user_id ? ` · ${userLabel(session.user_id, currentUser, directory)}` : ""}
                  </span>
                  {mayAdjust(session) && (
                    <button
                      type="button"
                      className="icon-button"
                      aria-label={`Ändra passet ${session.started_at ? span(session.started_at, session.ended_at) : ""}`}
                      aria-expanded={editing === session.id}
                      disabled={busy}
                      onClick={() => setEditing(editing === session.id ? null : session.id)}
                    >
                      <Pencil size={16} />
                    </button>
                  )}
                </div>
                {session.adjusted_by && session.original_started_at && (
                  <p className="job-note">
                    Ändrat av {byUserLabel(session.adjusted_by, currentUser, directory)}. Klockan visade{" "}
                    {session.original_ended_at
                      ? span(session.original_started_at, session.original_ended_at)
                      : `start ${day(session.original_started_at)} ${time(session.original_started_at)}`}
                    .{session.adjust_reason ? ` Orsak: ${session.adjust_reason}.` : ""}
                  </p>
                )}
                {editing === session.id && mayAdjust(session) && (
                  <SessionEditor session={session} busy={busy} onAdjust={onAdjust} onClose={() => setEditing(null)} />
                )}
              </li>
            ))}
          </ul>
        </details>
      )}
    </section>
  );
}

export default JobClock;
