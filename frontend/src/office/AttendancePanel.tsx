import { useMemo, useState } from "react";
import { useSearchParams } from "react-router";
import { useApiQuery } from "../api/query";
import AttendanceCard from "../field/AttendanceCard";
import DayEditor from "../shared/DayEditor";
import DownloadButton from "../shared/DownloadButton";
import WeekToolbar from "../shared/WeekToolbar";
import { FLAG_LABELS, breaksText, daySpan, daysPath, durationText, sumDays, type AttendanceList, type WorkDay } from "../shared/attendance";
import { REPORT_FORMATS } from "../shared/download";
import { addDays, todayIso } from "../shared/lots";
import { workshopErrorMessage } from "../shared/messages";
import { can } from "../shared/roles";
import type { ApiRequest, WorkshopUser } from "../shared/types";
import { personName } from "../shared/utils";
import StaffReportPanel from "./StaffReportPanel";
import { dayLabel, weekDays, weekStart } from "./scheduleLogic";
import "../shared/attendance.css";

type Props = { apiRequest: ApiRequest; currentUser: WorkshopUser };
type Editing = { userId: string; date: string; day: WorkDay | null };

// Tidrapport: everyone's week for whoever does the wages, and for whoever
// leads the staff the work report.
function AttendancePanel({ apiRequest, currentUser }: Props) {
  const [params, setParams] = useSearchParams();
  const leads = can(currentUser.role, "view_staff_report");
  const showsReport = leads && params.get("visa") === "rapport";
  const today = todayIso();
  const [start, setStart] = useState(() => weekStart(today));
  const [editing, setEditing] = useState<Editing | null>(null);
  const list = useApiQuery<AttendanceList>(daysPath(start, addDays(start, 6)));
  const dates = weekDays(start, true);
  const days = useMemo(() => list.data?.days ?? [], [list.data]);
  const people = list.data?.people ?? [];

  const cell = (userId: string, name: string, date: string) => {
    const own = days.filter((day) => day.user_id === userId && day.date === date);
    const button = (day: WorkDay | null) => (
      <button
        key={day?.id ?? "none"}
        type="button"
        className="attendance-cell"
        aria-label={`${name}, ${dayLabel(date)}: ${day ? daySpan(day) : "skriv in tid"}`}
        aria-expanded={editing !== null && editing.userId === userId && editing.date === date && editing.day?.id === day?.id}
        title={day?.breaks.length ? breaksText(day) : undefined}
        onClick={() => setEditing({ userId, date, day })}
      >
        {!day && (
          <span className="add" aria-hidden="true">
            +
          </span>
        )}
        {day && (
          <>
            <span>{daySpan(day)}</span>
            <span className="muted">
              {durationText(day.present_seconds)}
              {day.break_seconds > 0 && `, rast ${durationText(day.break_seconds)}`}
            </span>
            {(day.adjusted_by || day.added_by) && <span className="muted">Ändrad</span>}
            {day.flags.map((flag) => (
              <span key={flag} className="attendance-flag">
                {FLAG_LABELS[flag]}
              </span>
            ))}
          </>
        )}
      </button>
    );
    if (own.length) return own.map(button);
    return date <= today ? button(null) : null;
  };

  const show = (report: boolean) => {
    setEditing(null);
    setParams(report ? { visa: "rapport" } : {});
  };

  return (
    <div className="job-form attendance-panel">
      <AttendanceCard />
      {leads && (
        <div className="segmented">
          <button type="button" aria-pressed={!showsReport} onClick={() => show(false)}>
            Tider
          </button>
          <button type="button" aria-pressed={showsReport} onClick={() => show(true)}>
            Arbetsrapport
          </button>
        </div>
      )}
      <WeekToolbar
        start={start}
        onStart={(monday) => {
          setStart(monday);
          setEditing(null);
        }}
      >
        {!showsReport && (
          <div className="job-row">
            {REPORT_FORMATS.map(({ format, label }) => (
              <DownloadButton
                key={format}
                className="button secondary"
                fileName={`tider-${start}.${format}`}
                fetchFile={() => apiRequest(`/workshop/attendance/days.${format}?from=${start}&to=${addDays(start, 6)}`)}
              >
                {label} till lönen
              </DownloadButton>
            ))}
          </div>
        )}
      </WeekToolbar>
      {list.error !== null && <p className="job-error">{workshopErrorMessage(list.error, "Kunde inte hämta tiderna.")}</p>}
      {showsReport ? (
        <StaffReportPanel monday={start} />
      ) : (
        <>
          {editing && (
            <div className="job-card">
              <strong>
                {personName(people.find((person) => person.id === editing.userId)?.email ?? "")} · {dayLabel(editing.date)}
              </strong>
              <DayEditor
                key={`${editing.userId}|${editing.date}|${editing.day?.id ?? ""}`}
                day={editing.day}
                userId={editing.userId}
                date={editing.date}
                currentUserId={currentUser.id}
                mayRemove
                onClose={() => setEditing(null)}
              />
            </div>
          )}
          <div className="table-wrap">
            <table className="table attendance-week">
              <thead>
                <tr>
                  <th scope="col">Namn</th>
                  {dates.map((date) => (
                    <th scope="col" key={date}>
                      {dayLabel(date)}
                    </th>
                  ))}
                  <th scope="col" className="number">Närvaro</th>
                  <th scope="col" className="number">På kundjobb</th>
                  <th scope="col" className="number">Övrig tid</th>
                </tr>
              </thead>
              <tbody>
                {people.map((person) => {
                  const total = sumDays(days.filter((day) => day.user_id === person.id));
                  return (
                    <tr key={person.id}>
                      <th scope="row">{personName(person.email)}</th>
                      {dates.map((date) => (
                        <td key={date}>{cell(person.id, personName(person.email), date)}</td>
                      ))}
                      <td className="number">{durationText(total.present)}</td>
                      <td className="number">{durationText(total.job)}</td>
                      <td className="number">{durationText(total.other)}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          <p className="job-note">
            Tryck på en dag för att rätta den eller skriva in tid. Närvaron är utan rast. Övrig tid är närvaro som inte är på ett kundjobb, till exempel
            städning eller inventering. Övertid och OB räknas inte ut.
          </p>
        </>
      )}
    </div>
  );
}

export default AttendancePanel;
