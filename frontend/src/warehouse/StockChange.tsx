import { ArrowRight } from "lucide-react";
import { useApiQuery } from "../api/query";
import type { Part, PartAvailability } from "../shared/types";
import { formatQuantity } from "../shared/quantities";
import { available } from "./availability";
import type { PlaceChange } from "./stockChange";

type Props = {
  part: Part;
  // One row per place; empty until place and quantity are chosen.
  changes: PlaceChange[];
};

/** The same box on every page that moves stock: what the article has now,
 * and what each place has before and after. */
function StockChange({ part, changes }: Props) {
  const spokenFor = useApiQuery<PartAvailability[]>("/workshop/stock-availability").data;
  const reserved = spokenFor?.find((item) => item.part_id === part.id)?.reserved ?? 0;
  const free = available(part, spokenFor?.find((item) => item.part_id === part.id));
  return (
    <div className="stock-change" aria-live="polite">
      <p>
        <span>
          Fysiskt <strong>{formatQuantity(part.stock_quantity, part.unit)}</strong>
        </span>
        <span>
          Reserverat <strong>{formatQuantity(reserved, part.unit)}</strong>
        </span>
        <span>
          Tillgängligt <strong className={free < 0 ? "warning" : ""}>{formatQuantity(free, part.unit)}</strong>
        </span>
      </p>
      {changes.length > 0 && (
        <ul>
          {changes.map((change) => (
            <li key={change.place}>
              <span>{change.place}</span>
              <strong>
                {formatQuantity(change.before, part.unit)}
                <ArrowRight size={14} role="img" aria-label="blir" />
                <span className={change.after < 0 ? "warning" : ""}>{formatQuantity(change.after, part.unit)}</span>
              </strong>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default StockChange;
