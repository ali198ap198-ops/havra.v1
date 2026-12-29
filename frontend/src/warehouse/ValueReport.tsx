import { useState } from "react";
import { useApiQuery } from "../api/query";
import DataTable from "../shared/DataTable";
import { formatMoney } from "../shared/jobLogic";
import { workshopErrorMessage } from "../shared/messages";
import type { ValueReport as Report, WorkTask } from "../shared/types";
import { TASKS, estimatedHours } from "./insights";
import { percentText } from "./stockCounts";

const hoursText = (hours: number) => `${hours.toLocaleString("sv-SE", { maximumFractionDigits: hours < 10 ? 1 : 0 })} h`;

/** Värdet av Havra: what the app found, what became of it, and the money
 * in its four stages, never added together. */
function ValueReport() {
  const [months, setMonths] = useState("12");
  // How long each task used to take, by the user's own word.
  const [minutes, setMinutes] = useState<Partial<Record<WorkTask, string>>>({});
  const { data, error } = useApiQuery<Report>(`/workshop/reports/value?months=${months}`);
  const saved = data ? estimatedHours(data.work_done, minutes) : null;

  return (
    <div className="wh-report wide">
      <h2>Värdet av Havra</h2>
      <p className="part-picker-hint">
        Vad appen har hittat, vad som blev av det och vad det ledde till. Beloppen är olika steg och ska inte läggas ihop.
      </p>
      <div className="report-period">
        <label>
          Period
          <select className="panel-select" value={months} onChange={(event) => setMonths(event.target.value)}>
            {["1", "3", "6", "12", "24"].map((value) => (
              <option key={value} value={value}>
                {value === "1" ? "Senaste månaden" : `Senaste ${value} månaderna`}
              </option>
            ))}
          </select>
        </label>
      </div>
      {error && !data ? (
        <p className="job-error">{workshopErrorMessage(error, "Kunde inte hämta rapporten.")}</p>
      ) : !data ? (
        <p className="wh-muted">Hämtar rapporten...</p>
      ) : (
        <>
          <h3>Pengar</h3>
          <dl className="count-figures">
            <div>
              <dt>Möjligt</dt>
              <dd>{formatMoney(data.potential_amount)}</dd>
              <small>material som kan saknas på en order, inte kontrollerat</small>
            </div>
            <div>
              <dt>Bekräftat</dt>
              <dd>{formatMoney(data.confirmed_amount)}</dd>
              <small>lagt till på order av en person efter en varning</small>
            </div>
            <div>
              <dt>Fakturerat</dt>
              <dd>{formatMoney(data.invoiced_amount)}</dd>
              <small>den del av det bekräftade som är fakturerad</small>
            </div>
            <div>
              <dt>Betalt</dt>
              <dd>{data.paid_amount === null ? "–" : formatMoney(data.paid_amount)}</dd>
              <small>{data.paid_amount === null ? "kräver ett anslutet ekonomisystem" : "enligt ekonomisystemet"}</small>
            </div>
            <div>
              <dt>Faktisk besparing</dt>
              <dd>–</dd>
              <small>kan appen inte räkna ut, för den vet inte vad som hade hänt annars</small>
            </div>
          </dl>

          <h3>Fel och avvikelser</h3>
          {data.identified === 0 ? (
            <p className="part-picker-hint">Appen har inte hittat några avvikelser under perioden.</p>
          ) : (
            <>
              <div className="data-table-wrap">
                <DataTable>
                  <thead>
                    <tr>
                      <th>Typ</th>
                      <th className="num">Hittade</th>
                      <th className="num">Öppna</th>
                      <th className="num">Bekräftade</th>
                      <th className="num">Åtgärdade</th>
                      <th className="num">Försvann</th>
                      <th className="num">Inget fel</th>
                    </tr>
                  </thead>
                  <tbody>
                    {[...data.groups, { ...data, group: "all", title: "Totalt" }].map((row) => (
                      <tr key={row.group} className={row.group === "all" ? "total" : undefined}>
                        <td>{row.title}</td>
                        <td className="num">{row.identified}</td>
                        <td className="num">{row.open}</td>
                        <td className="num">{row.confirmed}</td>
                        <td className="num">{row.fixed}</td>
                        <td className="num">{row.gone}</td>
                        <td className="num">{row.dismissed}</td>
                      </tr>
                    ))}
                  </tbody>
                </DataTable>
              </div>
              <p className="part-picker-hint">
                Bekräftade har en orsak som någon har angett men är inte klara. Åtgärdade är avslutade av en person. Försvann
                betyder att det inte längre är så, till exempel för att varor kom in. Glömt material: {data.material_warnings}{" "}
                varningar under perioden, {data.material_added} ledde till att material lades till.
              </p>
            </>
          )}

          <h3>Lagerprecision</h3>
          {data.accuracy_months.length === 0 ? (
            <p className="part-picker-hint">Ingen inventering har godkänts under perioden.</p>
          ) : (
            <ul className="accuracy-months">
              {data.accuracy_months.map((each) => (
                <li key={each.month}>
                  <span>{each.month}</span>
                  <progress max={100} value={Number(each.accuracy_percent ?? 0)} aria-label={`Lagerprecision ${each.month}`} />
                  <span>
                    {percentText(each.accuracy_percent)} <small>av {each.lines} rader</small>
                  </span>
                </li>
              ))}
            </ul>
          )}

          <details className="value-time">
          <summary>Uppskatta sparad tid</summary>
          <p className="part-picker-hint">
            Appen räknar hur många gånger den har gjort något. Hur lång tid det tog förut vet bara ni, så skriv in det. Siffran
            är en uppskattning och sparas inte.
          </p>
          <div className="data-table-wrap">
            <DataTable>
              <thead>
                <tr>
                  <th>Uppgift</th>
                  <th className="num">Antal</th>
                  <th>Minuter per styck förut</th>
                </tr>
              </thead>
              <tbody>
                {data.work_done.map(({ task, count }) => (
                  <tr key={task}>
                    <td>{TASKS[task]}</td>
                    <td className="num">{count}</td>
                    <td>
                      <input
                        className="panel-select quantity-input"
                        inputMode="decimal"
                        aria-label={`Minuter: ${TASKS[task]}`}
                        value={minutes[task] ?? ""}
                        onChange={(event) => setMinutes({ ...minutes, [task]: event.target.value })}
                      />
                    </td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          </div>
          {saved !== null && (
            <p role="status">
              <strong>Uppskattning: omkring {hoursText(saved)}</strong> under perioden, om det tog så lång tid som ni skrev.
            </p>
          )}
          </details>
        </>
      )}
    </div>
  );
}

export default ValueReport;
