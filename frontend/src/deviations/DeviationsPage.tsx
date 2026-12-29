import { useRef, useState } from "react";
import { Link, useNavigate, useParams, useSearchParams } from "react-router";
import { ChevronRight, CircleCheck, Plus } from "lucide-react";
import { useApiQuery } from "../api/query";
import { PATHS } from "../app/navigation";
import { formatMoney } from "../shared/jobLogic";
import { workshopErrorMessage } from "../shared/messages";
import type { UserRole } from "../shared/roles";
import { formatDateTime } from "../shared/utils";
import DeviationView from "./DeviationView";
import ReportDeviation from "./ReportDeviation";
import {
  DECISION_LABELS,
  DEVIATION_STATUS_LABELS,
  SEVERITY_LABELS,
  VIEW_LABELS,
  deviationPath,
  filterParams,
  listPath,
  mayHandle,
  readFilter,
  type Deviation,
  type DeviationFilter,
  type DeviationList,
  type DeviationView as View,
  type Severity,
} from "./deviations";
import "./deviations.css";

const PAGE = 50;

// Avvikelser: everything that does not add up in the stock and on the
// orders, the most severe first. Every number opens exactly the rows it
// counts, because both come from the same answer.
function DeviationsPage({ role }: { role: UserRole }) {
  const navigate = useNavigate();
  const openId = useParams().deviationId ?? null;
  const [params, setParams] = useSearchParams();
  const filter = readFilter(params);
  const [limit, setLimit] = useState(PAGE);
  const [reporting, setReporting] = useState(false);
  // Looked for when the typing pauses.
  const typing = useRef<ReturnType<typeof setTimeout>>(undefined);
  const query = useApiQuery<DeviationList>(listPath(filter, limit));
  // While another choice is fetched the last answer stays, so the page
  // does not jump.
  const [shown, setShown] = useState<DeviationList | undefined>(query.data);
  if (query.data && query.data !== shown) setShown(query.data);
  const list = query.data ?? shown;

  const change = (part: Partial<DeviationFilter>) => {
    setLimit(PAGE);
    const next = filterParams({ ...filter, ...part });
    if (openId) navigate(`${PATHS.deviations}?${new URLSearchParams(next).toString()}`);
    else setParams(next, { replace: true });
  };
  const everything = list ? list.groups.reduce((sum, each) => sum + each.count, 0) : 0;
  const money = list?.money;

  return (
    <div className={`job-page wide deviations${openId ? " open" : ""}`}>
      <div className="job-row spread deviations-head">
        <h1>Avvikelser</h1>
        {mayHandle(role, "other") && !reporting && (
          <button type="button" className="button secondary" onClick={() => setReporting(true)}>
            <Plus size={18} aria-hidden="true" /> Rapportera avvikelse
          </button>
        )}
      </div>
      {reporting && (
        <ReportDeviation
          onCancel={() => setReporting(false)}
          onReported={(made) => {
            setReporting(false);
            navigate(deviationPath(made.id));
          }}
        />
      )}

      <div className="segmented page-tabs" role="group" aria-label="Visa">
        {(Object.keys(VIEW_LABELS) as View[]).map((view) => (
          <button key={view} type="button" aria-pressed={filter.view === view} onClick={() => change({ view, group: null, severity: null })}>
            {VIEW_LABELS[view]} {list ? <span className="count">{list.views[view]}</span> : null}
          </button>
        ))}
      </div>

      {money && filter.view === "todo" && (
        <dl className="deviation-money">
          <div>
            <dt>Möjlig missad debitering</dt>
            <dd>{formatMoney(money.possible_amount)}</dd>
            <small>Ett förslag. Inget är debiterat.</small>
          </div>
          <div>
            <dt>Tillagt, inte fakturerat</dt>
            <dd>{formatMoney(money.added_amount)}</dd>
            <small>Material ni har lagt till på order.</small>
          </div>
          <div>
            <dt>Fakturerat</dt>
            <dd>{formatMoney(money.invoiced_amount)}</dd>
            <small>Tillagt material på fakturerade order.</small>
          </div>
        </dl>
      )}

      {list && (
        <div className="deviation-filters">
          <div className="deviation-chips" role="group" aria-label="Typ av avvikelse">
            <button type="button" aria-pressed={!filter.group} onClick={() => change({ group: null })}>
              Alla <b>{everything}</b>
            </button>
            {list.groups.map((each) => (
              <button key={each.group} type="button" aria-pressed={filter.group === each.group} onClick={() => change({ group: each.group })}>
                {each.title} <b>{each.count}</b>
              </button>
            ))}
          </div>
          <div className="job-row wrap">
            <input
              className="job-search"
              type="search"
              defaultValue={filter.search}
              placeholder="Sök artikel, order eller text"
              aria-label="Sök avvikelse"
              onChange={(event) => {
                const search = event.target.value;
                clearTimeout(typing.current);
                typing.current = setTimeout(() => change({ search }), 350);
              }}
            />
            {filter.view !== "info" && (
              <select
                aria-label="Allvarlighetsgrad"
                value={filter.severity ?? ""}
                onChange={(event) => change({ severity: (event.target.value || null) as Severity | null })}
              >
                <option value="">Alla allvarlighetsgrader</option>
                {(Object.keys(SEVERITY_LABELS) as Severity[])
                  .filter((each) => filter.view === "done" || each !== "info")
                  .map((each) => (
                    <option key={each} value={each}>
                      {SEVERITY_LABELS[each]} ({list.severities[each]})
                    </option>
                  ))}
              </select>
            )}
            <label className="job-check">
              <input type="checkbox" checked={filter.mine} onChange={(event) => change({ mine: event.target.checked })} /> Mina
            </label>
          </div>
        </div>
      )}

      {query.error !== null && <p className="job-error">{workshopErrorMessage(query.error, "Kunde inte hämta avvikelserna.")}</p>}
      {!list ? (
        query.error === null && <p className="job-note">Går igenom lagret och ordrarna...</p>
      ) : (
        <div className="deviation-columns">
          <div className="deviation-list">
            {list.items.length === 0 ? (
              <p className="job-empty">
                <CircleCheck size={18} aria-hidden="true" /> {filter.group || filter.severity || filter.search || filter.mine ? "Inget stämmer med det du har valt." : filter.view === "done" ? "Inget är avslutat än." : "Inga avvikelser just nu."}
              </p>
            ) : (
              <ul className="job-list">
                {list.items.map((each) => (
                  <Row key={each.id} deviation={each} filter={filter} open={each.id === openId} />
                ))}
              </ul>
            )}
            {list.total > list.items.length && (
              <button type="button" className="button secondary" onClick={() => setLimit(limit + PAGE)}>
                Visa fler ({list.items.length} av {list.total})
              </button>
            )}
          </div>
          {openId && (
            <DeviationView
              key={openId}
              id={openId}
              role={role}
              onClose={() => navigate(`${PATHS.deviations}?${new URLSearchParams(filterParams(filter)).toString()}`)}
            />
          )}
        </div>
      )}
    </div>
  );
}

function Row({ deviation: each, filter, open }: { deviation: Deviation; filter: DeviationFilter; open: boolean }) {
  const amount = each.confirmed_amount ?? each.amount;
  return (
    <li>
      <Link className="job-list-item" to={deviationPath(each.id, filter)} aria-current={open ? "true" : undefined}>
        <span className="job-list-main">
          <span className="deviation-tags">
            <span className={`severity ${each.severity}`}>{SEVERITY_LABELS[each.severity]}</span>
            <strong>{each.title}</strong>
          </span>
          <span>{each.description}</span>
          <span className="job-muted">
            {[
              each.order_number && `Order ${each.order_number}`,
              DEVIATION_STATUS_LABELS[each.status],
              each.decision && DECISION_LABELS[each.decision],
              each.assigned_name,
              formatDateTime(each.decided_at ?? each.detected_at),
            ]
              .filter(Boolean)
              .join(" · ")}
          </span>
        </span>
        {amount !== null && Number(amount) !== 0 && <span className="deviation-amount">{formatMoney(amount)}</span>}
        <ChevronRight size={20} aria-hidden="true" />
      </Link>
    </li>
  );
}

export default DeviationsPage;
