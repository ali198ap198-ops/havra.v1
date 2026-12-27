import { useState } from "react";
import { useNavigate } from "react-router";
import { ChevronLeft, Pencil, Plus } from "lucide-react";
import { useApiQuery } from "../api/query";
import { PATHS } from "../app/navigation";
import { dayLabel, weekDays, weekStart } from "../office/scheduleLogic";
import DayEditor from "../shared/DayEditor";
import WeekToolbar from "../shared/WeekToolbar";
import {
  FLAG_LABELS,
  billedText,
  breaksText,
  daySpan,
  daysPath,
  durationText,
  fourWeeks,
  reportPath,
  shareText,
  sumDays,
  type AttendanceList,
  type StaffReport,
} from "../shared/attendance";
import { addDays, todayIso } from "../shared/lots";
import { workshopErrorMessage } from "../shared/messages";
import { hasOwnJobs } from "../shared/roles";
import type { WorkshopUser } from "../shared/types";
import AttendanceCard from "./AttendanceCard";

// "Mina tider": the person's own days, to check and correct, and the same
// figures about them as their boss sees.
function MyTimePage({ currentUser }: { currentUser: WorkshopUser }) {
  const navigate = useNavigate();
  const back = hasOwnJobs(currentUser.role) ? { path: PATHS.myJobs, label: "Mina jobb" } : { path: PATHS.attendance, label: "Tidrapport" };
  const today = todayIso();
  const [start, setStart] = useState(() => weekStart(today));
  const [editing, setEditing] = useState<string | null>(null);
  const list = useApiQuery<AttendanceList>(daysPath(start, addDays(start, 6), true));
  const period = fourWeeks(start);
  const report = useApiQuery<StaffReport>(reportPath(period.from, period.to, true)).data;
  const row = report?.enabled ? report.people[0] : undefined;
  const days = list.data?.days ?? [];
  const total = sumDays(days);

  return (
    <div className="job-page">
      <button type="button" className="button ghost back" onClick={() => navigate(back.path)}>
        <ChevronLeft size={18} /> {back.label}
      </button>
      <h1>Mina tider</h1>
      <AttendanceCard onMyTime />
      <section className="job-card">
        <WeekToolbar
          start={start}
          onStart={(monday) => {
            setStart(monday);
            setEditing(null);
          }}
        />
        {list.error !== null && <p className="job-error">{workshopErrorMessage(list.error, "Kunde inte hämta tiderna.")}</p>}
        <ul className="attendance-days">
          {weekDays(start, true)
            .filter((date) => date <= today)
            .flatMap((date) => {
              const own = days.filter((day) => day.date === date);
              return (own.length ? own : [null]).map((day) => {
                const key = day?.id ?? date;
                return (
                  <li key={key}>
                    <div className="job-row spread">
                      <span>
                        <strong>{dayLabel(date)}</strong> {day ? daySpan(day) : <span className="job-muted">Ingen tid</span>}
                        {day && (
                          <span className="job-muted">
                            {" "}
                            · {durationText(day.present_seconds)}
                            {day.breaks.length > 0 && ` · ${breaksText(day)}`}
                            {(day.adjusted_by || day.added_by) && " · ändrad"}
                          </span>
                        )}
                        {day?.flags.map((flag) => (
                          <span key={flag} className="attendance-flag">
                            {" "}
                            · {FLAG_LABELS[flag]}
                          </span>
                        ))}
                      </span>
                      <button
                        type="button"
                        className="icon-button"
                        aria-label={`${day ? "Ändra" : "Skriv in"} ${dayLabel(date)}`}
                        aria-expanded={editing === key}
                        onClick={() => setEditing(editing === key ? null : key)}
                      >
                        {day ? <Pencil size={16} /> : <Plus size={16} />}
                      </button>
                    </div>
                    {editing === key && (
                      <DayEditor
                        day={day}
                        userId={currentUser.id}
                        date={date}
                        currentUserId={currentUser.id}
                        mayRemove={false}
                        onClose={() => setEditing(null)}
                      />
                    )}
                  </li>
                );
              });
            })}
        </ul>
        <p className="job-note">
          Veckan: {durationText(total.present)} närvaro, varav {durationText(total.job)} på kundjobb och {durationText(total.other)} övrig tid. Rättar du
          en tid ser kontoret vad klockan visade.
        </p>
      </section>
      {row && (
        <section className="job-card">
          <h2>Din arbetsrapport, fyra veckor</h2>
          <p>
            {shareText(row.job_share)} av närvaron på kundjobb · {row.jobs_done} jobb klara · debiterat {billedText(row)} klockat
          </p>
          <p className="job-note">Det här är samma siffror som din chef ser om dig.</p>
        </section>
      )}
    </div>
  );
}

export default MyTimePage;
