import { useState, type FormEvent } from "react";
import { Plus, Trash2 } from "lucide-react";
import { useApiClient, useApiQuery } from "../api/query";
import { breaksText, dayChange, dayForm, daySpan, durationText, presentSeconds, type DayForm, type WorkDay } from "./attendance";
import { workshopErrorMessage } from "./messages";
import ReasonField from "./ReasonField";
import { buildUserDirectory, byUserLabel } from "./utils";

type Props = {
  // The day to correct; null writes in one that was never clocked.
  day: WorkDay | null;
  userId: string;
  date: string;
  currentUserId: string;
  mayRemove: boolean;
  onClose: () => void;
};

// Corrects a day at work, or writes in one: start, stop and breaks.
function DayEditor({ day, userId, date, currentUserId, mayRemove, onClose }: Props) {
  const client = useApiClient();
  const users = useApiQuery<{ id: string; email: string }[]>("/workshop/users").data;
  const directory = buildUserDirectory(users ?? []);
  const [form, setForm] = useState<DayForm>(() => dayForm(day, date));
  const [now, setNow] = useState(() => Date.now());
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState("");
  const [reason, setReason] = useState("");
  const change = dayChange(day, form, now);
  const body = "body" in change ? change.body : null;

  function edit(next: Partial<DayForm>) {
    setForm({ ...form, ...next });
    setNow(Date.now());
    setError("");
  }
  const editBreak = (index: number, next: Partial<DayForm["breaks"][number]>) =>
    edit({ breaks: form.breaks.map((each, at) => (at === index ? { ...each, ...next } : each)) });

  async function send(method: "POST" | "PATCH" | "DELETE") {
    setBusy(true);
    setError("");
    try {
      await client.request(day ? `/workshop/attendance/days/${day.id}` : "/workshop/attendance/days", {
        method,
        ...(method === "DELETE" ? {} : { body: JSON.stringify({ ...body, reason: reason.trim(), ...(day ? {} : { user_id: userId }) }) }),
      });
      onClose();
    } catch (err) {
      setError(workshopErrorMessage(err, "Tiden kunde inte sparas."));
      setBusy(false);
    }
  }

  function submit(event: FormEvent) {
    event.preventDefault();
    if (body && !busy && reason.trim()) void send(day ? "PATCH" : "POST");
  }

  return (
    <form className="basis-edit" onSubmit={submit}>
      <div className="job-row wrap">
        <label className="job-field grow">
          <span>In</span>
          <input type="datetime-local" value={form.start} onChange={(event) => edit({ start: event.target.value })} />
        </label>
        <label className="job-field grow">
          <span>Ut{day?.ended_at === null ? " (tomt: fortfarande inne)" : ""}</span>
          <input type="datetime-local" value={form.stop} onChange={(event) => edit({ stop: event.target.value })} />
        </label>
      </div>
      {form.breaks.map((each, index) => (
        <div className="job-row wrap" key={index}>
          <label className="job-field grow">
            <span>Rast från</span>
            <input type="datetime-local" value={each.start} onChange={(event) => editBreak(index, { start: event.target.value })} />
          </label>
          <label className="job-field grow">
            <span>Rast till</span>
            <input type="datetime-local" value={each.stop} onChange={(event) => editBreak(index, { stop: event.target.value })} />
          </label>
          <button
            type="button"
            className="icon-button"
            aria-label={`Ta bort rast ${index + 1}`}
            onClick={() => edit({ breaks: form.breaks.filter((_, at) => at !== index) })}
          >
            <Trash2 size={16} />
          </button>
        </div>
      ))}
      <button
        type="button"
        className="button ghost"
        onClick={() => edit({ breaks: [...form.breaks, { start: `${form.start.slice(0, 10)}T12:00`, stop: `${form.start.slice(0, 10)}T12:30` }] })}
      >
        <Plus size={16} aria-hidden="true" /> Lägg till rast
      </button>
      {"problem" in change ? (
        <p className="job-note warn">{change.problem}</p>
      ) : (
        <p className="job-note">Närvaron blir {durationText(presentSeconds(change.body, now))} utan rast.</p>
      )}
      {day?.adjusted_by && (
        <p className="job-note">
          Ändrat av {byUserLabel(day.adjusted_by, { id: currentUserId }, directory)}.
          {day.clocked && ` Klockan visade ${daySpan(day.clocked)}${day.clocked.breaks.length ? `, ${breaksText(day.clocked)}` : ", ingen rast"}.`}
          {day.adjust_reason && ` Orsak: ${day.adjust_reason}.`}
        </p>
      )}
      {day?.added_by && <p className="job-note">Inskrivet i efterhand av {byUserLabel(day.added_by, { id: currentUserId }, directory)}.</p>}
      {body && <ReasonField value={reason} onChange={setReason} />}
      {error && (
        <p className="job-error" role="alert">
          {error}
        </p>
      )}
      <div className="job-row wrap">
        <button type="submit" className="button primary" disabled={busy || !body || !reason.trim()}>
          Spara
        </button>
        <button type="button" className="button ghost" onClick={onClose}>
          Avbryt
        </button>
        {day && mayRemove && (
          <button type="button" className="button danger" disabled={busy} onClick={() => (removing ? void send("DELETE") : setRemoving(true))}>
            {removing ? "Ja, ta bort dagen" : "Ta bort dagen"}
          </button>
        )}
      </div>
    </form>
  );
}

export default DayEditor;
