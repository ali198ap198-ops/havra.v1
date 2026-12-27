import { useEffect, useState, type FormEvent } from "react";
import { workshopErrorMessage } from "../shared/messages";
import type { ApiRequest, WorkshopUser } from "../shared/types";
import { buildUserDirectory, byUserLabel, EMPTY_USER_DIRECTORY, type UserDirectory } from "../shared/utils";
import { pricesForm, pricesPayload, rulesForm, rulesPayload, type PricesForm, type RulesForm } from "./billingLogic";
import CampaignsCard from "./CampaignsCard";
import SaveBar from "./SaveBar";
import type { Person, Prices } from "../shared/jobTypes";

type Props = {
  apiRequest: ApiRequest;
  currentUser: WorkshopUser;
};

const PRICE_FIELDS: { key: keyof PricesForm; label: string; unit: string; empty: string }[] = [
  { key: "hourly_rate", label: "Timpris", unit: "kr/h", empty: "" },
  { key: "travel_rate", label: "Restid", unit: "kr/h", empty: "Tomt: samma som timpriset på ordern." },
  { key: "callout_fee", label: "Framkörning", unit: "kr per gång", empty: "Tomt: kontoret sätter priset på varje order." },
  { key: "mileage_rate", label: "Milersättning", unit: "kr/km", empty: "Tomt: kontoret sätter priset på varje order." },
  { key: "vat_percent", label: "Moms", unit: "%", empty: "" },
];

// "Priser och kampanjer" under Inställningar, Fakturering: what the work
// costs, the rules for the van and the clock, and the campaigns. For those
// who invoice.
function PricesPage({ apiRequest, currentUser }: Props) {
  const [prices, setPrices] = useState<Prices | null>(null);
  const [priceForm, setPriceForm] = useState<PricesForm | null>(null);
  const [rules, setRules] = useState<RulesForm | null>(null);
  const [directory, setDirectory] = useState<UserDirectory>(EMPTY_USER_DIRECTORY);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  function show(loaded: Prices) {
    setPrices(loaded);
    setPriceForm(pricesForm(loaded));
    setRules(rulesForm(loaded));
  }

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      apiRequest("/workshop/prices") as Promise<Prices>,
      (apiRequest("/workshop/users") as Promise<Person[]>).catch(() => [] as Person[]),
    ])
      .then(([loaded, users]) => {
        if (cancelled) return;
        show(loaded);
        setDirectory(buildUserDirectory(users));
      })
      .catch((err) => {
        if (!cancelled) setError(workshopErrorMessage(err, "Kunde inte hämta priserna."));
      });
    return () => {
      cancelled = true;
    };
  }, [apiRequest]);

  if (!prices || !priceForm || !rules) {
    return error ? <p className="job-error">{error}</p> : <p className="job-note">Hämtar priserna...</p>;
  }

  const parsedPrices = pricesPayload(priceForm);
  const parsedRules = rulesPayload(rules);
  const priceProblem = "problem" in parsedPrices ? parsedPrices.problem : "";
  const ruleProblem = "problem" in parsedRules ? parsedRules.problem : "";
  const changed = JSON.stringify(priceForm) !== JSON.stringify(pricesForm(prices)) || JSON.stringify(rules) !== JSON.stringify(rulesForm(prices));

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !changed || !("body" in parsedPrices) || !("body" in parsedRules)) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      show((await apiRequest("/workshop/prices", {
        method: "PUT",
        body: JSON.stringify({ ...parsedPrices.body, ...parsedRules.body }),
      })) as Prices);
      setNotice("Sparat. Priserna gäller order som inte är fakturerade.");
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte spara."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="company-page">
      <form className="company-page" onSubmit={(event) => void submit(event)}>
        <section className="job-card job-form">
          <h2>Priser</h2>
          <p className="job-note">
            Exklusive moms. Ett timpris på ordern går före kundens, och kundens går före företagets. Fakturerade order behåller
            sina priser.
          </p>
          {!prices.configured && <p className="job-note warn">Priserna är standardvärden tills de sparas här första gången.</p>}
          <div className="form-grid">
            {PRICE_FIELDS.map((field) => (
              <label key={field.key} className="job-field">
                <span>
                  {field.label} ({field.unit})
                </span>
                <input
                  value={priceForm[field.key]}
                  inputMode="decimal"
                  required={field.empty === ""}
                  onChange={(event) => setPriceForm({ ...priceForm, [field.key]: event.target.value })}
                />
                {field.empty && <small className="job-muted">{field.empty}</small>}
              </label>
            ))}
          </div>
          {prices.updated_at && (
            <p className="job-note">
              Senast ändrade {prices.updated_at.slice(0, 10)}
              {prices.updated_by ? ` av ${byUserLabel(prices.updated_by, currentUser, directory)}` : ""}.
            </p>
          )}
          {priceProblem && <p className="job-note warn">{priceProblem}</p>}
        </section>

        <section className="job-card job-form">
          <h2>Servicebil, påslag och klocka</h2>
          <div className="form-grid">
            <label className="job-field">
              <span>Servicebil: fast avgift inom (km, enkel väg)</span>
              <input
                value={rules.callout_radius_km}
                inputMode="decimal"
                onChange={(event) => setRules({ ...rules, callout_radius_km: event.target.value })}
              />
              <small className="job-muted">Framkörning en gång per dag. Längre bort räknas milersättning fram och tillbaka.</small>
            </label>
            <label className="job-field">
              <span>Påslag på inköpspris (%)</span>
              <input
                value={rules.parts_markup_percent}
                inputMode="decimal"
                onChange={(event) => setRules({ ...rules, parts_markup_percent: event.target.value })}
              />
              <small className="job-muted">För orderlagda delar som saknar pris och för legoarbete. Tomt: inget påslag.</small>
            </label>
            <label className="job-field">
              <span>Gratis samtal upp till (minuter)</span>
              <input
                value={rules.free_support_minutes}
                inputMode="numeric"
                onChange={(event) => setRules({ ...rules, free_support_minutes: event.target.value })}
              />
              <small className="job-muted">Längre samtal faktureras per påbörjad kvart.</small>
            </label>
            <label className="job-check">
              <input
                type="checkbox"
                checked={rules.auto_start_clock}
                onChange={(event) => setRules({ ...rules, auto_start_clock: event.target.checked })}
              />
              Klockan startar när teknikern öppnar sin order
            </label>
          </div>
          {ruleProblem && <p className="job-note warn">{ruleProblem}</p>}
        </section>

        <SaveBar changed={changed} busy={busy} error={error} notice={notice} blocked={priceProblem !== "" || ruleProblem !== ""} />
      </form>
      <CampaignsCard apiRequest={apiRequest} canEdit />
    </div>
  );
}

export default PricesPage;
