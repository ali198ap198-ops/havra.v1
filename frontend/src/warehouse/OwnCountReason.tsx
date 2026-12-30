import { useId } from "react";

const REASONS = ["Jag är ensam på plats", "Ingen annan får godkänna", "Räknat tillsammans med en kollega"];

type Props = { value: string; onChange: (value: string) => void };

// Why whoever counted also approves: a common reason as a button, or in own
// words. Shown in the audit log.
function OwnCountReason({ value, onChange }: Props) {
  const id = useId();
  return (
    <div className="reason-field">
      <label className="job-field" htmlFor={id}>
        <span>Du har räknat här själv. Varför godkänner du din egen räkning?</span>
      </label>
      <div className="reason-picks">
        {REASONS.map((reason) => (
          <button key={reason} type="button" className="chip" aria-pressed={value === reason} onClick={() => onChange(reason)}>
            {reason}
          </button>
        ))}
      </div>
      <input id={id} value={value} maxLength={500} placeholder="Välj ovan eller skriv själv" onChange={(event) => onChange(event.target.value)} />
      <small>Anledningen syns i ändringsloggen.</small>
    </div>
  );
}

export default OwnCountReason;
