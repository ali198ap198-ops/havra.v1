import { useApiQuery } from "../api/query";
import type { BillingWarning } from "../shared/jobTypes";
import type { Deviation } from "./deviations";
import MaterialActions, { type Act } from "./MaterialActions";

type Props = { warnings: BillingWarning[]; busy: boolean; act: Act };

/** The warnings before an invoice. Material that seems to be missing can
 * be added, or explained, where it is read. */
function WarningList({ warnings, busy, act }: Props) {
  return (
    <ul>
      {warnings.map((warning) => (
        <li key={`${warning.code}:${warning.text}`}>
          {warning.text}
          {warning.code === "missing_material" && warning.deviation_id && <Missing id={warning.deviation_id} busy={busy} act={act} />}
        </li>
      ))}
    </ul>
  );
}

function Missing({ id, busy, act }: { id: string; busy: boolean; act: Act }) {
  const deviation = useApiQuery<Deviation>(`/workshop/deviations/${id}`).data;
  return deviation && ["open", "investigating"].includes(deviation.status) ? (
    <MaterialActions deviation={deviation} busy={busy} act={act} />
  ) : null;
}

export default WarningList;
