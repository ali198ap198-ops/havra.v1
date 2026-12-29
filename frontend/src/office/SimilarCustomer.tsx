import { useEffect, useRef } from "react";
import type { SimilarQuestion } from "./useRegistrySend";

// Before a customer who may already be in the list is saved.
function SimilarCustomer({ question }: { question: SimilarQuestion | null }) {
  const box = useRef<HTMLDivElement>(null);
  const text = question?.text;
  // The form is long on a phone: bring the question into view.
  useEffect(() => {
    if (text) box.current?.scrollIntoView({ block: "center" });
  }, [text]);
  if (!question) return null;
  return (
    <div className="invoice-confirm" role="alertdialog" aria-label="Kunden kan finnas redan" ref={box}>
      <p>
        <strong>{question.text}</strong>
      </p>
      <p className="job-note">
        Är det samma kund ska den inte läggas till en gång till. Är det två olika kunder med samma namn kan du spara, och
        skriv gärna organisationsnumret så att de går att skilja åt.
      </p>
      <div className="job-row wrap">
        <button type="button" className="button secondary" autoFocus onClick={() => question.answer(false)}>
          Spara inte
        </button>
        <button type="button" className="button primary" onClick={() => question.answer(true)}>
          Det är en annan kund, spara
        </button>
      </div>
    </div>
  );
}

export default SimilarCustomer;
