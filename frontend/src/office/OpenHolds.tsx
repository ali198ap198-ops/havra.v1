import { Link } from "react-router";
import { useApiQuery } from "../api/query";
import { jobPath } from "../app/navigation";
import { formatMoney } from "../shared/jobLogic";
import type { OpenInvoiceHold, Person } from "../shared/jobTypes";
import type { UserRole } from "../shared/roles";
import { buildUserDirectory } from "../shared/utils";

const NOBODY: Person[] = [];

function ageText(days: number): string {
  if (days === 0) return "sedan idag";
  return days === 1 ? "sedan igår" : `i ${days} dagar`;
}

// Every supplier's invoice an order waits for: how long, who follows it up
// and what it is expected to be on.
function OpenHolds({ role }: { role: UserRole }) {
  const holds = useApiQuery<OpenInvoiceHold[]>("/workshop/work-orders/invoice-holds").data ?? [];
  const people = buildUserDirectory(useApiQuery<Person[]>("/workshop/users").data ?? NOBODY);
  if (holds.length === 0) return null;
  const expected = holds.reduce((sum, hold) => sum + Number(hold.expected_amount ?? 0), 0);
  return (
    <>
      <div className="job-list-heading">
        <h2 className="job-subhead">
          Väntande leverantörsfakturor <span className="count">{holds.length}</span>
        </h2>
        {expected > 0 && <p className="job-note">Väntat belopp {formatMoney(expected)} exkl. moms.</p>}
      </div>
      <ul className="job-list job-lines">
        {holds.map((hold) => (
          <li key={hold.id}>
            <Link className="job-list-item" to={jobPath(role, hold.work_order_id)}>
              <span className="job-list-main">
                <strong>
                  {hold.supplier} · order {hold.order_number}
                  {hold.customer_name ? ` · ${hold.customer_name}` : ""}
                </strong>
                {hold.note && <span>{hold.note}</span>}
                <span className="job-muted">
                  Väntat {ageText(hold.age_days)}
                  {hold.expected_date && (
                    <span className={hold.overdue ? "job-late" : undefined}>
                      {" "}
                      · {hold.overdue ? "skulle ha kommit" : "väntas"} {hold.expected_date}
                    </span>
                  )}
                  {" · "}
                  {hold.responsible_id ? `${people.get(hold.responsible_id) ?? "Okänd"} följer upp` : "ingen följer upp"}
                  {hold.expected_amount ? ` · ${formatMoney(hold.expected_amount)}` : ""}
                </span>
              </span>
            </Link>
          </li>
        ))}
      </ul>
    </>
  );
}

export default OpenHolds;
