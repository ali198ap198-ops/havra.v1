import { useState } from "react";
import { ClipboardList, PackageOpen, PackagePlus } from "lucide-react";
import { useApiClient, useApiQuery } from "../api/query";
import { workshopErrorMessage } from "../shared/messages";
import { formatQuantity } from "../shared/quantities";
import { kitLeft, kitName, type KitPart } from "../shared/serviceKit";
import type { JobLine, ServiceKit } from "../shared/jobTypes";
import type { PlannedPart } from "../shared/types";

type Props = {
  jobPath: string;
  lines: JobLine[];
  mayTake: boolean;
  // The office puts the kit on the picking list.
  mayPlan: boolean;
  // Parts already waited for are not ordered again.
  ordered: string[];
  busy: boolean;
  onTake: (parts: KitPart[]) => void;
  onOrder: (parts: KitPart[]) => void;
};

// The filters and oil used at the same service last time, on this machine
// or another of the same model: the whole kit in one press.
function ServiceKitCard({ jobPath, lines, mayTake, mayPlan, ordered, busy, onTake, onOrder }: Props) {
  const client = useApiClient();
  const kit = useApiQuery<ServiceKit | null>(`${jobPath}/service-kit`).data ?? null;
  const plannedPath = `${jobPath}/planned-parts`;
  const planned = useApiQuery<PlannedPart[]>(mayPlan ? plannedPath : null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  if (!kit) return null;
  const left = kitLeft(kit, lines);
  if (left.length === 0) return null;
  const missing = left.filter((part) => part.stock < part.quantity && !ordered.includes(part.part_id));
  const have = left.filter((part) => part.stock >= part.quantity);
  const plannedIds = new Set((planned.data ?? []).map((line) => line.part_id));
  const unplanned = kit.parts.filter((part) => !plannedIds.has(part.part_id));

  async function plan() {
    setSaving(true);
    setError("");
    try {
      const current = (planned.data ?? []).map((line) => ({ part_id: line.part_id, quantity: line.quantity }));
      const added = unplanned.map((part) => ({ part_id: part.part_id, quantity: part.quantity }));
      await client.request(plannedPath, { method: "PUT", body: JSON.stringify({ lines: [...current, ...added] }) });
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte lägga till i planerat material."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <section className="job-card service-kit">
      <h2>Förslag på servicesats</h2>
      <p className="job-note">
        Det här gick åt vid {kitName(kit)} på {kit.same_machine ? "samma maskin" : `en annan ${kit.model} (${kit.machine_number})`}
        {kit.completed_at ? ` ${kit.completed_at.slice(0, 10)}` : ""}, order {kit.order_number}.
      </p>
      <ul className="planned-list">
        {left.map((part) => (
          <li key={part.part_id}>
            <span>
              <strong>{part.name}</strong> <small className="job-muted">{part.article_number}</small>
            </span>
            <span>
              {formatQuantity(part.quantity, part.unit)}
              <small className={part.stock < part.quantity ? "job-late" : "job-muted"}> · {formatQuantity(part.stock, part.unit)} i lager</small>
            </span>
          </li>
        ))}
      </ul>
      <div className="job-row wrap">
        {mayTake && have.length > 0 && (
          <button type="button" className="button secondary" disabled={busy} onClick={() => onTake(have)}>
            <PackagePlus size={18} aria-hidden="true" /> {have.length === left.length ? "Lägg allt på ordern" : "Lägg det som finns på ordern"}
          </button>
        )}
        {mayPlan && planned.data && unplanned.length > 0 && (
          <button type="button" className="button secondary" disabled={busy || saving} onClick={() => void plan()}>
            <ClipboardList size={18} aria-hidden="true" /> Lägg på plocklistan
          </button>
        )}
        {missing.length > 0 && (mayTake || mayPlan) && (
          <button type="button" className="button secondary" disabled={busy} onClick={() => onOrder(missing)}>
            <PackageOpen size={18} aria-hidden="true" /> Beställ hem det som saknas
          </button>
        )}
      </div>
      {error && <p className="job-error">{error}</p>}
    </section>
  );
}

export default ServiceKitCard;
