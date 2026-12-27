import { useEffect, useState } from "react";
import { Link } from "react-router";
import { Coffee, LogIn, LogOut, Play } from "lucide-react";
import { useApiClient, useApiQuery } from "../api/query";
import { PATHS } from "../app/navigation";
import { useOffline } from "../offline/OfflineContext";
import {
  CLOCK_PATH,
  clockText,
  durationText,
  isForgotten,
  openBreak,
  presentSeconds,
  projectDay,
  type AttendanceAction,
  type MyAttendance,
} from "../shared/attendance";
import { workshopErrorMessage } from "../shared/messages";
import "../shared/attendance.css";

const DONE: Record<AttendanceAction, string> = {
  in: "Du är instämplad.",
  break: "Rasten är igång. Hade du ett jobb igång är det pausat.",
  resume: "Välkommen tillbaka. Jobbet du hade igång före rasten går igen.",
  out: "Du är utstämplad. Hade du ett jobb igång är det pausat.",
};

// The day at work: Stämpla in, Rast, Stämpla ut. Works without a
// connection; the presses keep their times.
function AttendanceCard({ onMyTime = false }: { onMyTime?: boolean }) {
  const client = useApiClient();
  const { entries } = useOffline();
  const mine = useApiQuery<MyAttendance>("/workshop/attendance/me");
  const [now, setNow] = useState(() => Date.now());
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 30_000);
    return () => clearInterval(timer);
  }, []);

  if (!mine.data) return null;
  const waiting = entries.some((entry) => entry.kind === "attendance");
  const day = projectDay(mine.data.day, entries);
  const rest = openBreak(day);
  const forgotten = day !== null && isForgotten(day, now);

  async function press(action: AttendanceAction) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await client.request(CLOCK_PATH, { method: "POST", body: JSON.stringify({ action }), queue: true });
      setNow(Date.now());
      setNotice(DONE[action]);
    } catch (err) {
      setError(workshopErrorMessage(err, "Stämplingen kunde inte sparas."));
    } finally {
      setBusy(false);
    }
  }

  const state = !day || forgotten ? "out" : rest ? "break" : "in";
  return (
    <section className="job-card attendance-card" aria-label="Stämpelklocka">
      <div className="attendance-clock">
        <div>
          <strong>
            <span className={`attendance-dot ${state}`} aria-hidden="true" />
            {forgotten ? "Du stämplade aldrig ut" : !day ? "Du är inte instämplad" : rest ? `Rast sedan ${clockText(rest.started_at)}` : `Inne sedan ${clockText(day.started_at)}`}
          </strong>
          <div className="job-muted">
            {forgotten ? (
              onMyTime ? "Ange när du slutade på dagen här nedanför." : <Link to={PATHS.myTime}>Ange när du slutade</Link>
            ) : (
              <>
                {day && `${durationText(presentSeconds(day, now))} utan rast`}
                {day && !onMyTime && " · "}
                {!onMyTime && <Link to={PATHS.myTime}>Mina tider</Link>}
              </>
            )}
          </div>
        </div>
        {!forgotten && (
          <div className="attendance-buttons">
            {!day && (
              <button type="button" className="button primary" disabled={busy} onClick={() => void press("in")}>
                <LogIn size={18} aria-hidden="true" /> Stämpla in
              </button>
            )}
            {day &&
              (rest ? (
                <button type="button" className="button primary" disabled={busy} onClick={() => void press("resume")}>
                  <Play size={18} aria-hidden="true" /> Avsluta rast
                </button>
              ) : (
                <button type="button" className="button secondary" disabled={busy} onClick={() => void press("break")}>
                  <Coffee size={18} aria-hidden="true" /> Rast
                </button>
              ))}
            {day && (
              <button type="button" className="button secondary" disabled={busy} onClick={() => void press("out")}>
                <LogOut size={18} aria-hidden="true" /> Stämpla ut
              </button>
            )}
          </div>
        )}
      </div>
      {waiting && (
        <p className="job-note">
          <span className="pending-tag">Väntar på täckning</span> Stämplingen är sparad på telefonen med rätt tid.
        </p>
      )}
      {(error || notice) && (
        <p className={error ? "job-error" : "job-note"} role="status">
          {error || notice}
        </p>
      )}
    </section>
  );
}

export default AttendanceCard;
