import { Check } from "lucide-react";

const STEPS = ["Starta", "Räkna", "Granska", "Klart"] as const;

/** Where a count is on its way: start, count, review, done. */
function CountSteps({ step }: { step: 0 | 1 | 2 | 3 }) {
  return (
    <ol className="count-steps" aria-label="Steg i inventeringen">
      {STEPS.map((label, index) => (
        <li
          key={label}
          className={index < step ? "done" : index === step ? "current" : ""}
          aria-current={index === step ? "step" : undefined}
        >
          <span>{index < step || step === 3 ? <Check size={13} aria-label="Klart" /> : index + 1}</span>
          {label}
        </li>
      ))}
    </ol>
  );
}

export default CountSteps;
