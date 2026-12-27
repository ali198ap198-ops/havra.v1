import { useEffect, useRef, useState, type FormEvent } from "react";
import { ImagePlus, Trash2 } from "lucide-react";
import { workshopErrorMessage } from "../shared/messages";
import type { ApiRequest, WorkshopUser } from "../shared/types";
import { buildUserDirectory, byUserLabel, EMPTY_USER_DIRECTORY, type UserDirectory } from "../shared/utils";
import { pricesForm, pricesPayload, rulesForm, rulesPayload, type PricesForm, type RulesForm } from "./billingLogic";
import CampaignsCard from "./CampaignsCard";
import { COMPANY_FIELDS, CONTACT_FIELDS, companyForm, companyPayload, missingCompanyFields, type CompanyDetails, type CompanyForm } from "./companyDetails";
import type { Person, Prices } from "../shared/jobTypes";

type Props = {
  apiRequest: ApiRequest;
  currentUser: WorkshopUser;
  // Those who invoice change it; everyone else reads it.
  canEdit: boolean;
};

const PRICE_FIELDS: { key: keyof PricesForm; label: string; unit: string; empty: string }[] = [
  { key: "hourly_rate", label: "Timpris", unit: "kr/h", empty: "" },
  { key: "travel_rate", label: "Restid", unit: "kr/h", empty: "Tomt: samma som timpriset på ordern." },
  { key: "callout_fee", label: "Framkörning", unit: "kr per gång", empty: "Tomt: kontoret sätter priset på varje order." },
  { key: "mileage_rate", label: "Milersättning", unit: "kr/km", empty: "Tomt: kontoret sätter priset på varje order." },
  { key: "vat_percent", label: "Moms", unit: "%", empty: "" },
];

// What the logo will be once saved: unchanged, a new file, or none.
type LogoChange = { kind: "keep" } | { kind: "new"; file: File; url: string } | { kind: "remove" };

const MAX_LOGO_BYTES = 15 * 1024 * 1024;

// Everything about the company in one place: the logo and details printed
// on the customer's documents, and the prices. One Spara saves it all.
function CompanyPage({ apiRequest, currentUser, canEdit }: Props) {
  const [details, setDetails] = useState<(CompanyDetails & { logo_version: string | null }) | null>(null);
  const [prices, setPrices] = useState<Prices | null>(null);
  const [company, setCompany] = useState<CompanyForm | null>(null);
  const [priceForm, setPriceForm] = useState<PricesForm | null>(null);
  const [rules, setRules] = useState<RulesForm | null>(null);
  const [directory, setDirectory] = useState<UserDirectory>(EMPTY_USER_DIRECTORY);
  const [logoUrl, setLogoUrl] = useState<string | null>(null);
  const [logo, setLogo] = useState<LogoChange>({ kind: "keep" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let cancelled = false;
    Promise.all([
      apiRequest("/workshop/company-details") as Promise<CompanyDetails & { logo_version: string | null }>,
      apiRequest("/workshop/prices") as Promise<Prices>,
      (apiRequest("/workshop/users") as Promise<Person[]>).catch(() => [] as Person[]),
    ])
      .then(([loadedDetails, loadedPrices, users]) => {
        if (cancelled) return;
        setDetails(loadedDetails);
        setCompany(companyForm(loadedDetails));
        setPrices(loadedPrices);
        setPriceForm(pricesForm(loadedPrices));
        setRules(rulesForm(loadedPrices));
        setDirectory(buildUserDirectory(users));
      })
      .catch((err) => {
        if (!cancelled) setError(workshopErrorMessage(err, "Kunde inte hämta företagets uppgifter."));
      });
    return () => {
      cancelled = true;
    };
  }, [apiRequest]);

  // The saved logo, fetched again whenever a new one is saved.
  const logoVersion = details?.logo_version ?? null;
  useEffect(() => {
    if (!logoVersion) return;
    let cancelled = false;
    let url = "";
    (apiRequest(`/workshop/company-logo?v=${encodeURIComponent(logoVersion)}`) as Promise<Blob>)
      .then((blob) => {
        if (cancelled) return;
        url = URL.createObjectURL(blob);
        setLogoUrl(url);
      })
      .catch(() => {
        if (!cancelled) setLogoUrl(null);
      });
    return () => {
      cancelled = true;
      if (url) URL.revokeObjectURL(url);
    };
  }, [apiRequest, logoVersion]);

  // A picked file's preview is let go when it is replaced or saved.
  useEffect(() => {
    if (logo.kind !== "new") return;
    return () => URL.revokeObjectURL(logo.url);
  }, [logo]);

  if (!details || !prices || !company || !priceForm || !rules) {
    return error ? <p className="job-error">{error}</p> : <p className="job-note">Hämtar företagets uppgifter...</p>;
  }

  const parsedPrices = pricesPayload(priceForm);
  const parsedRules = rulesPayload(rules);
  const ruleProblem = "problem" in parsedRules ? parsedRules.problem : "";
  const priceProblem = "problem" in parsedPrices ? parsedPrices.problem : "";
  const detailsChanged = JSON.stringify(company) !== JSON.stringify(companyForm(details));
  const pricesChanged = JSON.stringify(priceForm) !== JSON.stringify(pricesForm(prices)) || JSON.stringify(rules) !== JSON.stringify(rulesForm(prices));
  const changed = detailsChanged || pricesChanged || logo.kind !== "keep";
  const missing = missingCompanyFields(company);
  const shownLogo = logo.kind === "new" ? logo.url : logo.kind === "remove" ? null : logoVersion ? logoUrl : null;

  function pickLogo(file: File | undefined) {
    if (!file) return;
    setNotice("");
    if (!file.type.startsWith("image/")) {
      setError("Loggan ska vara en bild: PNG, JPEG eller WebP.");
      return;
    }
    if (file.size > MAX_LOGO_BYTES) {
      setError("Bilden är större än 15 MB.");
      return;
    }
    setError("");
    setLogo({ kind: "new", file, url: URL.createObjectURL(file) });
  }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (busy || !changed || !("body" in parsedPrices) || !("body" in parsedRules) || !company) return;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      let savedDetails = details;
      if (logo.kind === "new") {
        const form = new FormData();
        form.append("file", logo.file);
        savedDetails = (await apiRequest("/workshop/company-logo", { method: "PUT", body: form })) as typeof details;
      } else if (logo.kind === "remove") {
        savedDetails = (await apiRequest("/workshop/company-logo", { method: "DELETE" })) as typeof details;
      }
      setLogo({ kind: "keep" });
      if (detailsChanged || pricesChanged) {
        const saved = (await apiRequest("/workshop/company", {
          method: "PUT",
          body: JSON.stringify({ details: companyPayload(company), prices: { ...parsedPrices.body, ...parsedRules.body } }),
        })) as { details: typeof details; prices: Prices };
        savedDetails = saved.details;
        setPrices(saved.prices);
        setPriceForm(pricesForm(saved.prices));
        setRules(rulesForm(saved.prices));
      }
      if (savedDetails) {
        setDetails(savedDetails);
        setCompany(companyForm(savedDetails));
      }
      setNotice("Sparat. Loggan och uppgifterna står på nästa servicerapport och fakturaunderlag.");
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte spara."));
    } finally {
      setBusy(false);
    }
  }

  const textField = (field: (typeof COMPANY_FIELDS)[number]) => (
    <label key={field.key} className="job-field">
      <span>{field.label}</span>
      <input
        value={company[field.key]}
        placeholder={`T.ex. ${field.example}`}
        maxLength={field.max}
        readOnly={!canEdit}
        onChange={(event) => setCompany({ ...company, [field.key]: event.target.value })}
      />
    </label>
  );

  return (
    <div className="company-page">
    <form className="company-page" onSubmit={(event) => void submit(event)}>
      <section className="job-card job-form">
        <h2>Logga</h2>
        <p className="job-note">Står överst på servicerapporter och fakturaunderlag. En PNG med genomskinlig bakgrund blir finast.</p>
        <div className="logo-row">
          <div className={`logo-preview${shownLogo ? "" : " empty"}`}>
            {shownLogo ? <img src={shownLogo} alt="Företagets logga" /> : <span>Ingen logga ännu</span>}
          </div>
          {canEdit && (
            <div className="logo-actions">
              <input
                ref={fileInput}
                type="file"
                accept="image/png,image/jpeg,image/webp"
                hidden
                aria-label="Välj logga"
                onChange={(event) => {
                  pickLogo(event.target.files?.[0]);
                  event.target.value = "";
                }}
              />
              <button type="button" className="button secondary" onClick={() => fileInput.current?.click()}>
                <ImagePlus size={16} aria-hidden="true" /> {shownLogo ? "Byt logga" : "Välj logga"}
              </button>
              {shownLogo && (
                <button type="button" className="button ghost" onClick={() => setLogo(logoVersion ? { kind: "remove" } : { kind: "keep" })}>
                  <Trash2 size={16} aria-hidden="true" /> Ta bort
                </button>
              )}
              {logo.kind !== "keep" && <small className="job-muted">Sparas när du trycker Spara.</small>}
            </div>
          )}
        </div>
      </section>

      <section className="job-card job-form">
        <h2>Kontakt</h2>
        <p className="job-note">
          Så når kunden er, och vem kunden ska fråga efter. Står på kundens PDF och i mejlen från appen. Svar på mejlen går till
          företagets e-post.
        </p>
        <div className="form-grid">{CONTACT_FIELDS.map(textField)}</div>
      </section>

      <section className="job-card job-form">
        <h2>Företagsuppgifter</h2>
        <p className="job-note">
          Står längst ned på servicerapporter och fakturaunderlag. Det som saknas skrivs ut som [FYLL I: ...], så det aldrig
          gissas.
        </p>
        {missing > 0 ? (
          <p className="job-note warn">{missing === 1 ? "1 uppgift saknas" : `${missing} uppgifter saknas`} på kundens PDF.</p>
        ) : (
          <p className="job-note ok">Allt som ska stå på kundens PDF är ifyllt.</p>
        )}
        <div className="form-grid">
          {COMPANY_FIELDS.map(textField)}
          <label className="job-field">
            <span>F-skatt</span>
            <select
              value={company.f_skatt}
              disabled={!canEdit}
              onChange={(event) => setCompany({ ...company, f_skatt: event.target.value as CompanyForm["f_skatt"] })}
            >
              <option value="">Inte angivet</option>
              <option value="yes">Godkänd för F-skatt</option>
              <option value="no">Ej godkänd för F-skatt</option>
            </select>
          </label>
        </div>
      </section>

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
                readOnly={!canEdit}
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
        {canEdit && priceProblem && <p className="job-note warn">{priceProblem}</p>}
      </section>

      <section className="job-card job-form">
        <h2>Servicebil, påslag och klocka</h2>
        <div className="form-grid">
          <label className="job-field">
            <span>Servicebil: fast avgift inom (km, enkel väg)</span>
            <input
              value={rules.callout_radius_km}
              inputMode="decimal"
              readOnly={!canEdit}
              onChange={(event) => setRules({ ...rules, callout_radius_km: event.target.value })}
            />
            <small className="job-muted">Framkörning en gång per dag. Längre bort räknas milersättning fram och tillbaka.</small>
          </label>
          <label className="job-field">
            <span>Påslag på inköpspris (%)</span>
            <input
              value={rules.parts_markup_percent}
              inputMode="decimal"
              readOnly={!canEdit}
              onChange={(event) => setRules({ ...rules, parts_markup_percent: event.target.value })}
            />
            <small className="job-muted">För orderlagda delar som saknar pris och för legoarbete. Tomt: inget påslag.</small>
          </label>
          <label className="job-field">
            <span>Gratis samtal upp till (minuter)</span>
            <input
              value={rules.free_support_minutes}
              inputMode="numeric"
              readOnly={!canEdit}
              onChange={(event) => setRules({ ...rules, free_support_minutes: event.target.value })}
            />
            <small className="job-muted">Längre samtal faktureras per påbörjad kvart.</small>
          </label>
          <label className="job-check">
            <input
              type="checkbox"
              checked={rules.auto_start_clock}
              disabled={!canEdit}
              onChange={(event) => setRules({ ...rules, auto_start_clock: event.target.checked })}
            />
            Klockan startar när teknikern öppnar sin order
          </label>
        </div>
        {canEdit && ruleProblem && <p className="job-note warn">{ruleProblem}</p>}
      </section>

      {canEdit && (
        <div className={`save-bar${changed || busy ? " floating" : ""}`}>
          <span className="save-bar-status" role="status">
            {error ? (
              <span className="job-error-text">{error}</span>
            ) : notice ? (
              <span className="job-ok-text">{notice}</span>
            ) : changed ? (
              "Du har ändringar som inte är sparade."
            ) : (
              "Allt är sparat."
            )}
          </span>
          <button type="submit" className="button primary" disabled={busy || !changed || priceProblem !== "" || ruleProblem !== ""}>
            {busy ? "Sparar..." : "Spara"}
          </button>
        </div>
      )}
      {!canEdit && error && <p className="job-error">{error}</p>}
    </form>
    <CampaignsCard apiRequest={apiRequest} canEdit={canEdit} />
    </div>
  );
}

export default CompanyPage;
