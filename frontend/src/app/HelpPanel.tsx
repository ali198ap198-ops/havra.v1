import { useEffect, useRef } from "react";
import { Link } from "react-router";
import { Footprints, Sparkles, X } from "lucide-react";
import { hasAssistant } from "../ai/assistant";
import type { UserRole } from "../shared/roles";
import { PATHS } from "./navigation";
import { GLOSSARY, helpFor } from "./help";
import HelpFilm from "./HelpFilm";

type Props = {
  role: UserRole;
  onClose: () => void;
  // Starts the tour; null when the role has none.
  onTour: (() => void) | null;
  onFeedback: () => void;
};

// "Så funkar det": a short film, the steps of the role's everyday work, the
// tour and the words of the trade. Opened from the ? in the top bar or the
// greeting for someone new.
function HelpPanel({ role, onClose, onTour, onFeedback }: Props) {
  const guide = helpFor(role);
  const closeRef = useRef<HTMLButtonElement>(null);

  useEffect(() => {
    closeRef.current?.focus();
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);

  return (
    <div className="help-backdrop" onClick={onClose}>
      <div
        className="help-panel"
        role="dialog"
        aria-modal="true"
        aria-labelledby="help-title"
        onClick={(event) => event.stopPropagation()}
      >
        <div className="help-head">
          <h2 id="help-title">{guide.title}</h2>
          <button ref={closeRef} type="button" className="icon-button" aria-label="Stäng hjälpen" onClick={onClose}>
            <X size={22} aria-hidden="true" />
          </button>
        </div>
        <HelpFilm />
        <ol className="help-steps">
          {guide.steps.map((step) => (
            <li key={step}>{step}</li>
          ))}
        </ol>
        {onTour && (
          <button type="button" className="button secondary help-ask" onClick={onTour}>
            <Footprints size={16} aria-hidden="true" />
            Visa mig runt i appen
          </button>
        )}
        {hasAssistant(role) && (
          <Link className="button secondary help-ask" to={PATHS.chat} onClick={onClose}>
            <Sparkles size={16} aria-hidden="true" />
            Fråga assistenten hur du gör
          </Link>
        )}
        <h3>Ord som är bra att kunna</h3>
        <dl className="help-glossary">
          {GLOSSARY.map(([term, meaning]) => (
            <div key={term}>
              <dt>{term}</dt>
              <dd>{meaning}</dd>
            </div>
          ))}
        </dl>
        <button type="button" className="button primary" onClick={onClose}>
          Jag förstår
        </button>
        <p className="help-feedback">
          Något som inte funkar, eller en idé?{" "}
          <button type="button" className="link-button" onClick={onFeedback}>
            Rapportera ett problem
          </button>
        </p>
      </div>
    </div>
  );
}

export default HelpPanel;
