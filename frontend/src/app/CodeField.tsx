import { codeDigits } from "./account";

type Props = { id: string; value: string; onChange: (code: string) => void };

/** The six digits from the e-mail. Phones offer the code from the message. */
function CodeField({ id, value, onChange }: Props) {
  return (
    <>
      <label htmlFor={id}>Kod från mejlet</label>
      <input
        id={id}
        className="code-input"
        inputMode="numeric"
        autoComplete="one-time-code"
        value={value}
        onChange={(event) => onChange(codeDigits(event.target.value))}
        pattern="[0-9]{6}"
        title="Sex siffror"
        placeholder="123456"
        required
        autoFocus
      />
    </>
  );
}

export default CodeField;
