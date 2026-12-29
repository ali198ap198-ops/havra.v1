import { useEffect, useEffectEvent, useRef, useState, type KeyboardEvent } from "react";
import { dateProblem } from "./dates";

type Props = {
  // "2026-12-07", or null for no day.
  value: string | null;
  disabled?: boolean;
  onSave: (value: string | null) => void;
};

// A day that is saved by itself. The browser reports a date for every
// digit typed ("0002-12-07" on the way to 2026), so a typed day is saved
// when the field is left or on Enter, never in the middle. A day picked in
// the calendar is saved at once. Nothing incomplete is ever saved, and the
// user is told when the old day stays.
function DateField({ value, disabled = false, onSave }: Props) {
  const saved = value ?? "";
  // What is typed and not saved yet; null when nothing is.
  const [draft, setDraft] = useState<string | null>(null);
  const [problem, setProblem] = useState("");
  const typing = useRef(false);

  function commit(next: string) {
    typing.current = false;
    setDraft(null);
    const wrong = dateProblem(next);
    setProblem(wrong);
    if (!wrong && next !== saved) onSave(next || null);
  }

  // The page is left in the middle: a whole day is saved, half a day not.
  const leave = useEffectEvent(() => {
    if (draft !== null && draft !== saved && !dateProblem(draft)) onSave(draft || null);
  });
  useEffect(() => () => leave(), []);

  function key(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "Escape") {
      typing.current = false;
      setDraft(null);
      setProblem("");
    } else if (event.key === "Enter") {
      event.preventDefault();
      event.currentTarget.blur();
    } else if (/^(\d|Backspace|Delete|ArrowUp|ArrowDown)$/.test(event.key)) {
      typing.current = true;
    }
  }

  return (
    <>
      <input
        type="date"
        min="2000-01-01"
        max="2100-12-31"
        value={draft ?? saved}
        disabled={disabled}
        aria-invalid={problem ? true : undefined}
        onKeyDown={key}
        onChange={(event) => {
          setProblem("");
          if (typing.current) setDraft(event.target.value);
          else commit(event.target.value);
        }}
        onBlur={(event) => {
          if (!typing.current) return;
          // Only some of day, month and year: the field shows the old day.
          if (event.target.validity.badInput) {
            typing.current = false;
            setDraft(null);
            setProblem("Datumet var inte helt ifyllt. Den gamla dagen står kvar.");
            // The half-typed parts are the browser's own: write over them.
            event.target.value = "";
            event.target.value = saved;
            return;
          }
          commit(event.target.value);
        }}
      />
      {problem && (
        <small className="job-error" role="alert">
          {problem}
        </small>
      )}
    </>
  );
}

export default DateField;
