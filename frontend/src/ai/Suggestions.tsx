import { useState } from "react";
import { Link } from "react-router";
import { ArrowRight, Lightbulb, X } from "lucide-react";
import { useApiQuery } from "../api/query";
import { todayIso } from "../shared/lots";
import { browserStorage } from "../shared/storage";
import type { Briefing } from "./assistant";
import { hideSuggestion, readHidden, suggestionsFor, type SuggestionArea } from "./needs";

type Props = {
  // The page it is on; null shows every suggestion the role gets.
  area: SuggestionArea | null;
};

/** What the assistant suggests next, with the reason and a link to where
 * it is done. Nothing happens until the user does it; one that is put
 * away stays away for the day. Shows nothing when there is nothing. */
function Suggestions({ area }: Props) {
  const all = useApiQuery<Briefing>("/assistant/briefing").data?.suggestions;
  const today = todayIso();
  const [hidden, setHidden] = useState(() => readHidden(browserStorage(), today));
  const shown = suggestionsFor(all, area, hidden);
  if (shown.length === 0) return null;
  return (
    <section className="suggestions card" aria-label="Förslag">
      <h2>
        <Lightbulb size={16} aria-hidden="true" /> Förslag
      </h2>
      <ul>
        {shown.map((each) => (
          <li key={each.key}>
            <div className="suggestion-text">
              <strong>{each.title}</strong>
              <span>{each.detail}</span>
            </div>
            <div className="suggestion-actions">
              {each.route && (
                <Link to={each.route}>
                  {each.label}
                  <ArrowRight size={13} aria-hidden="true" />
                </Link>
              )}
              <button
                type="button"
                className="icon-button"
                aria-label={`Dölj idag: ${each.title}`}
                title="Dölj idag"
                onClick={() => setHidden(hideSuggestion(browserStorage(), today, each.key))}
              >
                <X size={15} aria-hidden="true" />
              </button>
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default Suggestions;
