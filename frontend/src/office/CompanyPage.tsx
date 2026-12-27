import { useEffect, useRef, useState, type FormEvent } from "react";
import { ImagePlus, Trash2 } from "lucide-react";
import { workshopErrorMessage } from "../shared/messages";
import type { ApiRequest } from "../shared/types";
import SaveBar from "./SaveBar";
import { COMPANY_FIELDS, CONTACT_FIELDS, companyForm, companyPayload, missingCompanyFields, type CompanyDetails, type CompanyForm } from "./companyDetails";

type SavedDetails = CompanyDetails & { logo_version: string | null };

// What the logo will be once saved: unchanged, a new file, or none.
type LogoChange = { kind: "keep" } | { kind: "new"; file: File; url: string } | { kind: "remove" };

const MAX_LOGO_BYTES = 15 * 1024 * 1024;

// The company in one place: the logo and the details printed on the
// customer's documents. One Spara saves it all. For those who lead the
// company; the prices are the office's (PricesPage.tsx).
function CompanyPage({ apiRequest }: { apiRequest: ApiRequest }) {
  const [details, setDetails] = useState<SavedDetails | null>(null);
  const [company, setCompany] = useState<CompanyForm | null>(null);
  const [logoUrl, setLogoUrl] = useState<string | null>(null);
  const [logo, setLogo] = useState<LogoChange>({ kind: "keep" });
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    let cancelled = false;
    (apiRequest("/workshop/company-details") as Promise<SavedDetails>)
      .then((loaded) => {
        if (cancelled) return;
        setDetails(loaded);
        setCompany(companyForm(loaded));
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

  if (!details || !company) {
    return error ? <p className="job-error">{error}</p> : <p className="job-note">Hämtar företagets uppgifter...</p>;
  }

  const detailsChanged = JSON.stringify(company) !== JSON.stringify(companyForm(details));
  const changed = detailsChanged || logo.kind !== "keep";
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
    if (busy || !changed || !company) return;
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
      if (detailsChanged) {
        savedDetails = (await apiRequest("/workshop/company-details", {
          method: "PUT",
          body: JSON.stringify(companyPayload(company)),
        })) as SavedDetails;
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
        onChange={(event) => setCompany({ ...company, [field.key]: event.target.value })}
      />
    </label>
  );

  return (
    <form className="company-page" onSubmit={(event) => void submit(event)}>
      <section className="job-card job-form">
        <h2>Logga</h2>
        <p className="job-note">Står överst på servicerapporter och fakturaunderlag. En PNG med genomskinlig bakgrund blir finast.</p>
        <div className="logo-row">
          <div className={`logo-preview${shownLogo ? "" : " empty"}`}>
            {shownLogo ? <img src={shownLogo} alt="Företagets logga" /> : <span>Ingen logga ännu</span>}
          </div>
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
              onChange={(event) => setCompany({ ...company, f_skatt: event.target.value as CompanyForm["f_skatt"] })}
            >
              <option value="">Inte angivet</option>
              <option value="yes">Godkänd för F-skatt</option>
              <option value="no">Ej godkänd för F-skatt</option>
            </select>
          </label>
        </div>
      </section>

      <SaveBar changed={changed} busy={busy} error={error} notice={notice} />
    </form>
  );
}

export default CompanyPage;
