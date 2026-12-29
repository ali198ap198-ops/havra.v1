import { useState } from "react";
import { useApiQuery } from "../api/query";
import { describeEntry } from "../admin/auditLog";
import { byUserLabel, formatDateTime, type UserDirectory } from "../shared/utils";
import type { WorkshopUser } from "../shared/types";
import type { PriceChange } from "../shared/jobTypes";

// Who changed the discount, the prices and the billed hours of the order,
// from what to what. Read when it is opened.
function PriceHistory({ jobId, currentUser, directory }: { jobId: string; currentUser: WorkshopUser; directory: UserDirectory }) {
  const [open, setOpen] = useState(false);
  const query = useApiQuery<PriceChange[]>(open ? `/workshop/work-orders/${jobId}/price-history` : null);
  return (
    <details className="invoice-history" onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Ändrade priser och rabatter</summary>
      {query.error ? (
        <p className="job-note warn">Kunde inte hämta historiken.</p>
      ) : !query.data ? (
        <p className="job-note">Hämtar…</p>
      ) : query.data.length === 0 ? (
        <p className="job-note">Inga priser, rabatter eller timmar är ändrade på ordern.</p>
      ) : (
        <ul>
          {query.data.map((each) => (
            <li key={each.id}>
              <div>
                {describeEntry({ ...each, tenant_id: null, entity_type: "work_order", entity_id: jobId, request_id: null })}
                <small className="job-muted">
                  {" "}
                  {formatDateTime(each.created_at)} {byUserLabel(each.actor_id, currentUser, directory)}
                </small>
              </div>
            </li>
          ))}
        </ul>
      )}
    </details>
  );
}

export default PriceHistory;
