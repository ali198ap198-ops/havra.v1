import { useState } from "react";
import { useApiQuery } from "../api/query";
import DataTable from "../shared/DataTable";
import { formatMoney } from "../shared/jobLogic";
import { workshopErrorMessage } from "../shared/messages";
import type { CountAnalysis as Analysis, CountDifference } from "../shared/types";
import { percentText } from "./stockCounts";

type View = "parts" | "places" | "sites" | "months" | "reasons";
const VIEWS: Record<View, { label: string; heading: string }> = {
  parts: { label: "Per artikel", heading: "Artikel" },
  places: { label: "Per hylla", heading: "Plats" },
  sites: { label: "Per lager", heading: "Lager eller bil" },
  months: { label: "Per månad", heading: "Månad" },
  reasons: { label: "Per orsak", heading: "Orsak" },
};

/** What the approved counts found, with shortages and surpluses apart. */
function CountAnalysis() {
  const [months, setMonths] = useState("12");
  const [view, setView] = useState<View>("parts");
  const query = useApiQuery<Analysis>(`/workshop/stock-counts/analysis?months=${months}`);
  const found = query.data;

  return (
    <div className="wh-report count-analysis">
      <h2>Inventeringsanalys</h2>
      <p className="part-picker-hint">
        Godkända inventeringar och avstämningar. Lagerprecision är hur stor del av raderna som stämde. Brist och överskott
        visas var för sig, så att de inte döljer varandra.
      </p>
      <div className="report-period">
        <label>
          Period
          <select className="panel-select" value={months} onChange={(event) => setMonths(event.target.value)}>
            {["1", "3", "12", "24"].map((value) => (
              <option key={value} value={value}>
                {value === "1" ? "Senaste månaden" : `Senaste ${value} månaderna`}
              </option>
            ))}
          </select>
        </label>
        <label>
          Visa
          <select className="panel-select" value={view} onChange={(event) => setView(event.target.value as View)}>
            {(Object.keys(VIEWS) as View[]).map((each) => (
              <option key={each} value={each}>
                {VIEWS[each].label}
              </option>
            ))}
          </select>
        </label>
      </div>
      {query.error && !found ? (
        <p className="job-error">{workshopErrorMessage(query.error, "Kunde inte hämta analysen.")}</p>
      ) : !found ? (
        <p className="wh-muted">Hämtar analysen...</p>
      ) : found.lines === 0 ? (
        <p className="part-picker-hint">Ingen inventering har godkänts under perioden.</p>
      ) : (
        <>
          <dl className="count-figures">
            <div>
              <dt>Lagerprecision</dt>
              <dd>{percentText(found.accuracy_percent)}</dd>
              <small>
                {found.lines - found.wrong} av {found.lines} rader stämde
              </small>
            </div>
            <div>
              <dt>Brist</dt>
              <dd>{formatMoney(found.short_value)}</dd>
              <small>saknades vid räkning</small>
            </div>
            <div>
              <dt>Överskott</dt>
              <dd>{formatMoney(found.over_value)}</dd>
              <small>fanns men var inte i systemet</small>
            </div>
            <div>
              <dt>Total felvärde</dt>
              <dd>{formatMoney(found.absolute_value)}</dd>
              <small>netto {formatMoney(found.net_value)}</small>
            </div>
            <div>
              <dt>Återkommande</dt>
              <dd>{found.recurring_parts}</dd>
              <small>artiklar med fel mer än en gång</small>
            </div>
            <div>
              <dt>Tid per inventering</dt>
              <dd>{found.median_minutes === null ? "–" : `${found.median_minutes} min`}</dd>
              <small>{found.counts > 0 ? `median av ${found.counts}, pauser inräknade` : "inga inventeringar"}</small>
            </div>
          </dl>
          <Rows rows={found[view]} heading={VIEWS[view].heading} accuracy={view !== "reasons"} />
          <p className="part-picker-hint">
            Värdet räknas på dagens inköpspris, eller försäljningspris när inköpspris saknas.
            {found.without_price > 0 &&
              ` ${found.without_price} ${found.without_price === 1 ? "rad" : "rader"} med fel saknar pris och är inte med i beloppen.`}
          </p>
        </>
      )}
    </div>
  );
}

function Rows({ rows, heading, accuracy }: { rows: CountDifference[]; heading: string; accuracy: boolean }) {
  if (rows.length === 0) return <p className="part-picker-hint">Alla rader stämde.</p>;
  return (
    <div className="data-table-wrap">
      <DataTable className="data-table">
        <thead>
          <tr>
            <th>{heading}</th>
            <th className="num">Fel</th>
            {accuracy && <th className="num">Precision</th>}
            <th className="num">Brist</th>
            <th className="num">Överskott</th>
            <th className="num">Felvärde</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id ?? row.label}>
              <td>{row.label}</td>
              <td className="num">{accuracy ? `${row.wrong} av ${row.lines}` : row.wrong}</td>
              {accuracy && <td className="num">{percentText(row.accuracy_percent)}</td>}
              <td className="num">{formatMoney(row.short_value)}</td>
              <td className="num">{formatMoney(row.over_value)}</td>
              <td className="num">{formatMoney(row.absolute_value)}</td>
            </tr>
          ))}
        </tbody>
      </DataTable>
    </div>
  );
}

export default CountAnalysis;
