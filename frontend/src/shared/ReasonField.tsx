import { useId } from "react";
import { TIME_REASONS } from "./sessionTimes";

type Props = { value: string; onChange: (value: string) => void };

// Why a time is corrected: the common reasons as buttons, or in own words.
// Saved with the times before and after.
function ReasonField({ value, onChange }: Props) {
  const id = useId();
  return (
    <div className="reason-field">
      <label className="job-field" htmlFor={id}>
        <span>Varför ändras tiden?</span>
      </label>
      <div className="reason-picks">
        {TIME_REASONS.map((reason) => (
          <button key={reason} type="button" className="chip" aria-pressed={value === reason} onClick={() => onChange(reason)}>
            {reason}
          </button>
        ))}
      </div>
      <input id={id} value={value} maxLength={500} placeholder="Välj ovan eller skriv själv" onChange={(event) => onChange(event.target.value)} />
    </div>
  );
}

export default ReasonField;
