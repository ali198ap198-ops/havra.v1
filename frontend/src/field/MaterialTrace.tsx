import { formatLots } from "../shared/lots";
import { formatQuantity } from "../shared/quantities";
import { eventPlace } from "../shared/materialTrace";
import { formatDateTime, userLabel, type UserDirectory } from "../shared/utils";
import type { WorkshopUser } from "../shared/types";
import type { JobLine, MaterialEvent, StockPart } from "../shared/jobTypes";

type Props = {
  events: MaterialEvent[];
  lines: JobLine[];
  parts: StockPart[];
  currentUser: WorkshopUser;
  directory: UserDirectory;
};

// Every withdrawal to the order and every return from it, as the stock
// ledger has them: where, when, who, which batch. Also for a part that was
// returned in full and no longer is on the order.
function MaterialTrace({ events, lines, parts, currentUser, directory }: Props) {
  if (events.length === 0) return null;
  return (
    <details className="material-trace">
      <summary>Uttag och returer ({events.length})</summary>
      <ul>
        {events.map((event) => {
          const line = lines.find((each) => each.part_id === event.part_id) ?? parts.find((each) => each.id === event.part_id);
          const unit = line?.unit ?? "st";
          return (
            <li key={event.id}>
              <strong>
                {event.kind === "withdrawal" ? "Uttag" : "Retur"} {formatQuantity(event.quantity, unit)} {line?.name ?? "artikel"}
              </strong>
              <small>
                {event.kind === "withdrawal" ? "från" : "till"} {eventPlace(event)} · {formatDateTime(event.created_at)} ·{" "}
                {userLabel(event.user_id, currentUser, directory)}
                {event.lots.length > 0
                  ? ` · ${formatLots(event.lots, parts.find((part) => part.id === event.part_id)?.tracking ?? "batch")}`
                  : ""}
              </small>
              {event.shortfall > 0 && (
                <small className="warn">
                  Platsen visade {formatQuantity(event.shortfall, unit)} mindre än som togs. Den behöver räknas.
                </small>
              )}
            </li>
          );
        })}
      </ul>
    </details>
  );
}

export default MaterialTrace;
