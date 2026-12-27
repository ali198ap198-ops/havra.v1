import type { ReactNode } from "react";
import { ChevronLeft, ChevronRight } from "lucide-react";
import { weekDays, weekStart, weekTitle } from "../office/scheduleLogic";
import { addDays, todayIso } from "./lots";

type Props = { start: string; onStart: (monday: string) => void; children?: ReactNode };

// Which week is shown, and the buttons to the ones beside it.
function WeekToolbar({ start, onStart, children }: Props) {
  const current = weekStart(todayIso());
  return (
    <div className="attendance-toolbar">
      <div className="job-row">
        <button type="button" className="button ghost" aria-label="Förra veckan" onClick={() => onStart(addDays(start, -7))}>
          <ChevronLeft size={18} aria-hidden="true" />
        </button>
        <h2>{weekTitle(weekDays(start, true))}</h2>
        <button type="button" className="button ghost" aria-label="Nästa vecka" disabled={start >= current} onClick={() => onStart(addDays(start, 7))}>
          <ChevronRight size={18} aria-hidden="true" />
        </button>
        {start !== current && (
          <button type="button" className="button" onClick={() => onStart(current)}>
            Den här veckan
          </button>
        )}
      </div>
      {children}
    </div>
  );
}

export default WeekToolbar;
