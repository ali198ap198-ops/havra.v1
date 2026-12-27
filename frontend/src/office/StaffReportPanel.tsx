import { useState } from "react";
import { Link } from "react-router";
import { useApiClient, useApiQuery } from "../api/query";
import { PATHS } from "../app/navigation";
import { billedText, durationText, fourWeeks, reportPath, shareText, type StaffReport } from "../shared/attendance";
import { addDays, todayIso } from "../shared/lots";
import { workshopErrorMessage } from "../shared/messages";
import { personName } from "../shared/utils";
import { dayLabel } from "./scheduleLogic";

// How attendance and work on jobs compare, per person. Off until the
// company has told its staff and turned it on.
function StaffReportPanel({ monday }: { monday: string }) {
  const { request } = useApiClient();
  const [long, setLong] = useState(true);
  const period = long ? fourWeeks(monday) : { from: monday, to: addDays(monday, 6) };
  const query = useApiQuery<StaffReport>(reportPath(period.from, period.to));
  const [informed, setInformed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  async function turn(enabled: boolean) {
    setBusy(true);
    setError("");
    try {
      await request("/workshop/attendance/report", { method: "PUT", body: JSON.stringify({ enabled }) });
      setInformed(false);
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte ändra arbetsrapporten."));
    } finally {
      setBusy(false);
    }
  }

  const failed = error || (query.error !== null ? workshopErrorMessage(query.error, "Kunde inte hämta arbetsrapporten.") : "");
  if (!query.data) return failed ? <p className="job-error">{failed}</p> : <p className="job-note">Hämtar...</p>;

  if (!query.data.enabled)
    return (
      <section className="job-card">
        <h2>Arbetsrapporten är avstängd</h2>
        <p>
          Rapporten visar per person hur stor del av närvaron som är på kundjobb, hur många jobb som blivit klara och hur många timmar som debiterats. Alla
          ser sina egna siffror under Mina tider. Den använder bara stämplingar och arbetsordrar, aldrig plats eller vad någon gör på telefonen.
        </p>
        <p>
          <strong>Innan ni slår på den:</strong> berätta för personalen vad som mäts, varför och vem som ser det (GDPR). Kontrollera också om ni behöver
          förhandla med facket först (MBL).
        </p>
        <label className="job-check">
          <input type="checkbox" checked={informed} onChange={(event) => setInformed(event.target.checked)} /> Personalen är informerad
        </label>
        {failed && <p className="job-error">{failed}</p>}
        <button type="button" className="button primary" disabled={!informed || busy} onClick={() => void turn(true)}>
          Slå på arbetsrapporten
        </button>
      </section>
    );

  const people = query.data.people.filter((row) => row.present_seconds > 0 || row.unclocked_job_seconds > 0 || row.unfinished_days > 0 || row.jobs_done > 0);
  return (
    <>
      <div className="segmented attendance-period">
        <button type="button" aria-pressed={!long} onClick={() => setLong(false)}>
          Veckan
        </button>
        <button type="button" aria-pressed={long} onClick={() => setLong(true)}>
          Fyra veckor
        </button>
      </div>
      {failed && <p className="job-error">{failed}</p>}
      <div className="table-wrap">
        <table className="table attendance-report">
          <thead>
            <tr>
              <th scope="col">Namn</th>
              <th scope="col">Andel på kundjobb</th>
              <th scope="col" className="number">Närvaro</th>
              <th scope="col" className="number">På kundjobb</th>
              <th scope="col" className="number">Övrig tid</th>
              <th scope="col" className="number">Klara jobb</th>
              <th scope="col" className="number">Debiterat av klockat</th>
              <th scope="col">Att tänka på</th>
            </tr>
          </thead>
          <tbody>
            {people.length === 0 && (
              <tr>
                <td colSpan={8}>Ingen tid {dayLabel(period.from)} till {dayLabel(period.to)}.</td>
              </tr>
            )}
            {people.map((row) => (
              <tr key={row.user_id}>
                <th scope="row">{personName(row.email)}</th>
                <td className="attendance-share">
                  <span className="attendance-bar" aria-hidden="true">
                    <span style={{ width: `${Math.round((row.job_share ?? 0) * 100)}%` }} />
                  </span>
                  {shareText(row.job_share)}
                </td>
                <td className="number">{durationText(row.present_seconds)}</td>
                <td className="number">{durationText(row.job_seconds)}</td>
                <td className="number">{durationText(row.other_seconds)}</td>
                <td className="number">{row.jobs_done}</td>
                <td className="number">{billedText(row)}</td>
                <td>
                  {row.follow_up && <span className="status-pill warning">Stäm av</span>}{" "}
                  {row.unclocked_job_seconds >= 60 && <span className="muted">{durationText(row.unclocked_job_seconds)} jobb utan stämpling. </span>}
                  {row.unfinished_days > 0 && <span className="muted">Utstämpling saknas {row.unfinished_days} dag{row.unfinished_days > 1 ? "ar" : ""}.</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="job-note">
        "Stäm av" visas när mindre än hälften av minst åtta timmars närvaro är på kundjobb. Det säger inte varför: det kan vara lager, städning, väntan på
        delar, för få planerade jobb eller en glömd jobbklocka. Prata med personen innan du drar en slutsats. Alla ser sina egna siffror under Mina tider.
      </p>
      <div>
        <button type="button" className="button ghost" disabled={busy} onClick={() => void turn(false)}>
          Stäng av arbetsrapporten
        </button>
      </div>
    </>
  );
}

/** On the start page of whoever leads the staff: who to talk to. */
export function FollowUpNotice() {
  const today = todayIso();
  const report = useApiQuery<StaffReport>(reportPath(addDays(today, -6), today)).data;
  const names = (report?.people ?? []).filter((row) => row.follow_up).map((row) => personName(row.email));
  if (names.length === 0) return null;
  return (
    <p className="job-note">
      Arbetsrapporten, senaste sju dagarna: {names.join(", ")} har under hälften av närvaron på kundjobb.{" "}
      <Link to={`${PATHS.attendance}?visa=rapport`}>Öppna rapporten</Link>
    </p>
  );
}

export default StaffReportPanel;
