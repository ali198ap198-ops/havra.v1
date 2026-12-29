import { Link } from "react-router";
import { useApiQuery } from "../api/query";
import DataTable from "../shared/DataTable";
import { workshopErrorMessage } from "../shared/messages";
import { formatQuantity } from "../shared/quantities";
import type { Part, PartHistory } from "../shared/types";
import { formatMoney } from "../shared/jobLogic";
import { formatDateTime } from "../shared/utils";
import { partPath } from "../app/navigation";
import { findReplacement } from "./partSearch";

/** What the supplier says about a part it no longer sells. The number is
 * shown as the supplier's word, never as a promise that the part fits. */
export function ReplacementText({ part, parts }: { part: Part; parts: Part[] }) {
  const replacement = findReplacement(part, parts);
  return (
    <>
      {part.discontinued && "Leverantören säljer inte längre artikeln. "}
      {part.replacement_number ? (
        <>
          Leverantören anger{" "}
          {replacement ? (
            <Link to={partPath(replacement.id)}>
              {replacement.article_number} {replacement.name}
            </Link>
          ) : (
            <strong>{part.replacement_number}</strong>
          )}{" "}
          som ersättare{replacement ? "" : " (finns inte i ert register)"}. Kontrollera att den passar maskinen innan den används.
        </>
      ) : (
        "Ingen ersättare är angiven."
      )}
    </>
  );
}

/** How the part's prices have changed, and the machines it has been used
 * on. The server leaves the prices out for a reader who may not see them. */
export function PartHistorySection({ partId, unit }: { partId: string; unit: string }) {
  const { data, error } = useApiQuery<PartHistory>(`/workshop/parts/${partId}/history`);
  if (error) return <div className="notice error">{workshopErrorMessage(error, "Kunde inte hämta artikelns historik.")}</div>;
  if (!data) return null;
  const price = (value: string | null) => (value === null ? "–" : formatMoney(value));
  return (
    <>
      {data.prices.length > 0 && (
        <>
          <h3>Prishistorik</h3>
          <div className="data-table-wrap">
            <DataTable>
              <thead>
                <tr>
                  <th>När</th>
                  <th>Pris</th>
                  <th className="num">Från</th>
                  <th className="num">Till</th>
                  <th>Hur</th>
                </tr>
              </thead>
              <tbody>
                {data.prices.map((row) => (
                  <tr key={`${row.created_at}-${row.price}`}>
                    <td>{formatDateTime(row.created_at)}</td>
                    <td>{row.price === "sales" ? "Försäljning" : "Inköp"}</td>
                    <td className="num">{price(row.before)}</td>
                    <td className="num">{price(row.after)}</td>
                    <td>
                      {row.undone ? "Ångrad import" : row.price_file ? `Prisfil från ${row.price_file}` : "Ändrat i appen"}
                      {row.actor_email && <small className="part-row-description">{row.actor_email}</small>}
                    </td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          </div>
        </>
      )}
      <h3>Använd på maskiner</h3>
      {data.machines.length === 0 ? (
        <p className="part-picker-hint">Artikeln har inte använts på någon maskin ännu.</p>
      ) : (
        <>
          <p className="part-picker-hint">Från era egna arbetsordrar. Det säger var artikeln har suttit, inte vad den passar till.</p>
          <div className="data-table-wrap">
            <DataTable>
              <thead>
                <tr>
                  <th>Maskin</th>
                  <th className="num">Ordrar</th>
                  <th className="num">Antal</th>
                  <th>Senast</th>
                </tr>
              </thead>
              <tbody>
                {data.machines.map((machine) => (
                  <tr key={machine.machine_id}>
                    <td>
                      <strong>{machine.machine_number}</strong> {machine.name}
                    </td>
                    <td className="num">{machine.orders}</td>
                    <td className="num">{formatQuantity(machine.quantity, unit)}</td>
                    <td>{formatDateTime(machine.last_used)}</td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          </div>
        </>
      )}
    </>
  );
}
