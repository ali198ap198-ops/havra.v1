import { useApiQuery } from "../api/query";
import { formatMoney } from "../shared/jobLogic";
import { workshopErrorMessage } from "../shared/messages";
import { formatQuantity } from "../shared/quantities";
import type { ShrinkageReport } from "../shared/types";
import DataTable from "../shared/DataTable";

const signed = (value: number, unit: string) => `${value > 0 ? "+" : ""}${formatQuantity(value, unit)}`;

/**
 * Oil and other parts sold in decimals: what the jobs took against what
 * was missing when the tank was counted.
 */
function ShrinkageSection({ from, to }: { from: string; to: string }) {
  const query = useApiQuery<ShrinkageReport>(from && to && from <= to ? `/workshop/reports/shrinkage?from=${from}&to=${to}` : null);
  const report = query.data;
  if (query.error) return <p className="job-error">{workshopErrorMessage(query.error, "Kunde inte hämta svinnet.")}</p>;
  if (!report) return null;
  if (report.rows.length === 0) return <p className="part-picker-hint">Inga artiklar i liter eller meter har använts eller räknats under perioden.</p>;
  return (
    <>
      <div className="data-table-wrap">
        <DataTable className="data-table">
          <thead>
            <tr>
              <th>Artikel</th>
              <th className="num">Fakturerat på jobb</th>
              <th className="num">Eget bruk</th>
              <th className="num">Skillnad vid räkning</th>
              <th className="num">Värde</th>
              <th>Senast räknad</th>
            </tr>
          </thead>
          <tbody>
            {report.rows.map((row) => (
              <tr key={row.part_id}>
                <td>
                  <strong>{row.article_number}</strong> {row.name}
                </td>
                <td className="num">{formatQuantity(row.on_jobs, row.unit)}</td>
                <td className="num">{formatQuantity(row.internal, row.unit)}</td>
                <td className="num">{row.difference === 0 ? "–" : signed(row.difference, row.unit)}</td>
                <td className="num">{row.difference_value !== null && Number(row.difference_value) !== 0 ? formatMoney(row.difference_value) : "–"}</td>
                <td>
                  {row.last_counted ? row.last_counted.slice(0, 10) : "Aldrig"}
                  {row.count_due && <span className="status-pill warning">Dags att räkna</span>}
                </td>
              </tr>
            ))}
          </tbody>
        </DataTable>
      </div>
      {Number(report.missing_value) > 0 && (
        <p className="part-picker-hint">Det som saknades vid räkning är värt {formatMoney(report.missing_value)} i inköp.</p>
      )}
    </>
  );
}

export default ShrinkageSection;
