import { RECENT_ROWS } from "./stockChange";

/** Under a list of the latest movements: opens the rest of it. */
function ShowAll({ total, open, onToggle }: { total: number; open: boolean; onToggle: () => void }) {
  if (total <= RECENT_ROWS) return null;
  return (
    <button type="button" className="link-button show-all" onClick={onToggle}>
      {open ? `Visa bara de ${RECENT_ROWS} senaste` : `Visa alla ${total}`}
    </button>
  );
}

export default ShowAll;
