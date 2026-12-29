import type { ReactNode } from "react";
import { Link } from "react-router";
import { useApiQuery } from "../api/query";
import { formatMoney } from "../shared/jobLogic";
import { workshopErrorMessage } from "../shared/messages";
import type { KeyFigures } from "../shared/types";
import { PATHS, warehousePath } from "../app/navigation";
import { historyReaches, shortageText, waitText } from "./insights";
import { percentText } from "./stockCounts";

function Figure({ label, value, hint, to }: { label: string; value: string; hint?: ReactNode; to?: string }) {
  return (
    <div className="insight">
      <dt>{to ? <Link to={to}>{label}</Link> : label}</dt>
      <dd>
        <strong>{value}</strong>
        {hint && <small>{hint}</small>}
      </dd>
    </div>
  );
}

const kronor = (value: string) => formatMoney(Math.round(Number(value)));

/** Verksamhetsinsikter: the company's key figures, counted from its own
 * records. Money that may come and money that is added stand apart. */
function Insights() {
  const { data, error } = useApiQuery<KeyFigures>("/workshop/reports/insights");
  return (
    <section className="card wh-insights" aria-labelledby="wh-insights-title">
      <div className="wh-card-head">
        <h2 id="wh-insights-title">Verksamhetsinsikter</h2>
        {data?.billing && <Link to={warehousePath("reports")}>Värdet av Havra</Link>}
      </div>
      {error && !data ? (
        <div className="document-error">{workshopErrorMessage(error, "Kunde inte hämta nyckeltalen.")}</div>
      ) : !data ? (
        <p className="wh-muted">Hämtar nyckeltalen...</p>
      ) : (
        <Figures data={data} />
      )}
    </section>
  );
}

function Figures({ data }: { data: KeyFigures }) {
  const now = new Date(data.created_at);
  const noPrice = data.without_purchase_price;
  return (
    <>
      <div className="insight-groups">
        <div>
          <h3>Lager</h3>
          <dl>
            <Figure
              label="Totalt lagervärde"
              value={kronor(data.stock_value)}
              hint={noPrice > 0 ? `${noPrice} artiklar utan inköpspris är inte med` : "till inköpspris"}
              to={warehousePath("reports")}
            />
            <Figure
              label="Lagerprecision"
              value={data.accuracy_percent === null ? "–" : percentText(data.accuracy_percent)}
              hint={data.accuracy_lines > 0 ? `av ${data.accuracy_lines} räknade rader senaste året` : "inget har räknats senaste året"}
              to={warehousePath("stock-counts")}
            />
            {data.unused.map((each) =>
              historyReaches(data.history_from, each.months, now) ? (
                <Figure
                  key={each.months}
                  label={`Oanvänt i ${each.months} månader`}
                  value={kronor(each.stock_value)}
                  hint={`bundet i ${each.parts} ${each.parts === 1 ? "artikel" : "artiklar"}`}
                  to={warehousePath("reports")}
                />
              ) : (
                <Figure key={each.months} label={`Oanvänt i ${each.months} månader`} value="–" hint="historiken är för kort" />
              ),
            )}
          </dl>
        </div>
        <div>
          <h3>Avvikelser och debitering</h3>
          <dl>
            <Figure
              label="Öppna avvikelser"
              value={String(data.open_deviations)}
              hint={`lagervärde i dem omkring ${kronor(data.deviation_value)}`}
              to={PATHS.deviations}
            />
            {data.billing && (
              <>
                <Figure
                  label="Möjlig missad debitering"
                  value={kronor(data.billing.possible_amount)}
                  hint="en uppskattning, ingen har kontrollerat den"
                  to={PATHS.deviations}
                />
                <Figure
                  label="Bekräftat och tillagt på order"
                  value={kronor(data.billing.added_amount)}
                  hint="ännu inte fakturerat"
                />
                <Figure label="Återvunnet och fakturerat" value={kronor(data.billing.invoiced_amount)} hint="material som lades till efter en varning" />
              </>
            )}
            <Figure
              label="Utgångna batcher"
              value={String(data.expired_batches)}
              hint={data.expired_batches > 0 ? `värda ${kronor(data.expired_value)}` : "inga i lagret"}
              to={`${warehousePath("parts")}?visa=utgangna`}
            />
            <Figure
              label={`Går ut inom ${data.expiry_days} dagar`}
              value={kronor(data.expiring_value)}
              hint={`${data.expiring_batches} ${data.expiring_batches === 1 ? "batch" : "batcher"}`}
              to={`${warehousePath("parts")}?visa=utgangna`}
            />
          </dl>
        </div>
        <div>
          <h3>Jobb</h3>
          <dl>
            <Figure label="Risk för försening" value={String(data.late_risks)} hint={`av ${data.open_jobs} öppna jobb`} />
            <Figure label="Materialbrist inför jobb" value={String(data.short_parts)} hint={shortageText(data)} to={warehousePath("purchasing")} />
            <Figure
              label="Från färdigt till godkänt"
              value={waitText(data.approval_hours)}
              hint={data.approvals > 0 ? `i snitt för ${data.approvals} jobb, 90 dagar` : "inget jobb godkänt på 90 dagar"}
            />
            <Figure label="Väntar på godkännande" value={String(data.waiting_approval)} hint="färdiga jobb" />
          </dl>
        </div>
      </div>
      <p className="wh-muted">Räknat på era egna uppgifter just nu. Värden är till dagens inköpspris.</p>
    </>
  );
}

export default Insights;
