import { X } from "lucide-react";
import { APP_NAME } from "../shared/appName";
import type { TourStep } from "./tour";

type WelcomeProps = {
  // Without a tour (a platform administrator) only the film is offered.
  onTour: (() => void) | null;
  onFilm: () => void;
  onSkip: () => void;
};

/** The greeting for someone new, until they have been shown around or skip it. */
export function WelcomeCard({ onTour, onFilm, onSkip }: WelcomeProps) {
  return (
    <section className="welcome-card" aria-label={`Ny till ${APP_NAME}`}>
      <div>
        <strong>Ny till appen? Här är instruktionerna.</strong>
        <p>Vi visar dig sidorna du behöver, en i taget. Eller se filmen först.</p>
      </div>
      <div className="welcome-actions">
        {onTour && (
          <button type="button" className="button primary small" onClick={onTour}>
            Visa mig runt
          </button>
        )}
        <button type="button" className="button secondary small" onClick={onFilm}>
          Se filmen
        </button>
        <button type="button" className="button ghost small" onClick={onSkip}>
          Hoppa över
        </button>
      </div>
    </section>
  );
}

type TourProps = {
  steps: readonly TourStep[];
  index: number;
  onStep: (index: number) => void;
  onEnd: () => void;
};

/** One step of the tour, in a corner over the page it is about: the page
 * can be used meanwhile. */
export function TourCard({ steps, index, onStep, onEnd }: TourProps) {
  const step = steps[index];
  if (!step) return null;
  const last = index === steps.length - 1;
  return (
    <section className="tour-card" aria-label="Rundtur i appen">
      <div className="tour-head">
        <span className="muted">
          Steg {index + 1} av {steps.length}
        </span>
        <button type="button" className="icon-button" aria-label="Avsluta rundturen" onClick={onEnd}>
          <X size={18} aria-hidden="true" />
        </button>
      </div>
      <div aria-live="polite">
        <h2>{step.title}</h2>
        <p>{step.text}</p>
        {last && <p className="muted">Hjälpen finns alltid under frågetecknet högst upp.</p>}
      </div>
      <div className="tour-actions">
        {index > 0 && (
          <button type="button" className="button ghost small" onClick={() => onStep(index - 1)}>
            Tillbaka
          </button>
        )}
        <button type="button" className="button primary small" onClick={() => (last ? onEnd() : onStep(index + 1))}>
          {last ? "Klar, sätt igång" : "Nästa"}
        </button>
      </div>
    </section>
  );
}
