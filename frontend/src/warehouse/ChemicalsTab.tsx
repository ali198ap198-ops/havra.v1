import { useState, type FormEvent } from "react";
import { useSearchParams } from "react-router";
import { ArrowLeft, Download, Plus } from "lucide-react";
import { useApiClient, useApiQuery } from "../api/query";
import DataTable from "../shared/DataTable";
import DownloadButton from "../shared/DownloadButton";
import { addDays, todayIso } from "../shared/lots";
import { workshopErrorMessage } from "../shared/messages";
import { formatQuantity } from "../shared/quantities";
import type { Chemical, Part, WorkshopUser } from "../shared/types";
import { formatDateTime, userLabel } from "../shared/utils";
import { useUserDirectory } from "../shared/userDirectory";
import PartPicker from "./PartPicker";
import { ATTENTION, PICTOGRAMS, chemicalPlaces, filterChemicals, readFromCurrent } from "./chemicals";

type Props = { parts: Part[]; currentUser: WorkshopUser; canManage: boolean };

const json = (method: string, body: unknown) => ({ method, body: JSON.stringify(body) });

function Badges({ chemical }: { chemical: Chemical }) {
  if (chemical.attention.length === 0) return <span className="part-number-badge ok">Allt på plats</span>;
  return (
    <>
      {chemical.attention.map((each) => (
        <span key={each} className={`part-number-badge ${ATTENTION[each].tone}`}>
          {ATTENTION[each].text}
        </span>
      ))}
    </>
  );
}

function Pictograms({ codes }: { codes: string[] }) {
  if (codes.length === 0) return <>–</>;
  return (
    <span className="pictograms">
      {codes.map((code) => (
        <span key={code} title={code}>
          {PICTOGRAMS[code] ?? code}
        </span>
      ))}
    </span>
  );
}

/** Kemikalier: the articles that are chemical products, with their safety
 * data sheets. The app fills in nothing about hazards by itself. */
function ChemicalsTab({ parts, currentUser, canManage }: Props) {
  const [params, setParams] = useSearchParams();
  const openId = params.get("kemikalie");
  const { data, error } = useApiQuery<Chemical[]>("/workshop/chemicals");
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState("all");
  const [place, setPlace] = useState("");
  const [adding, setAdding] = useState(false);

  function open(id: string | null) {
    const next = new URLSearchParams(params);
    if (id) next.set("kemikalie", id);
    else next.delete("kemikalie");
    setParams(next);
  }

  if (error && !data) return <div className="notice error">{workshopErrorMessage(error, "Kunde inte hämta kemikalierna.")}</div>;
  if (!data) return <p className="part-picker-hint">Hämtar kemikalierna...</p>;
  const opened = data.find((each) => each.id === openId);
  if (opened) {
    return <ChemicalCard key={opened.id} chemical={opened} currentUser={currentUser} canManage={canManage} onClose={() => open(null)} />;
  }
  const visible = filterChemicals(data, { query, filter, place });
  const todo = data.filter((each) => each.attention.length > 0).length;

  return (
    <div className="chemicals">
      <p className="part-picker-hint">
        Registret hjälper er att hålla ordning på bladen och datumen. Faror, förvaring och skydd kommer bara från det någon har
        läst i säkerhetsdatabladet. Det är ingen garanti för att lagens krav är uppfyllda.
      </p>
      {canManage && !adding && (
        <button type="button" className="button secondary" onClick={() => setAdding(true)}>
          <Plus size={16} aria-hidden="true" /> Lägg till kemikalie
        </button>
      )}
      {adding && (
        <AddChemical
          parts={parts}
          known={data}
          onClose={() => setAdding(false)}
          onAdded={(id) => {
            setAdding(false);
            open(id);
          }}
        />
      )}
      {data.length === 0 ? (
        <section className="panel-card">
          <h2>Inga kemikalier i registret ännu</h2>
          <p className="part-picker-hint">
            {canManage
              ? "Lägg till de artiklar som är kemiska produkter, till exempel oljor, bromsvätska och avfettning, och ladda upp deras säkerhetsdatablad."
              : "Den som sköter artiklarna lägger till dem här."}
          </p>
        </section>
      ) : (
        <>
          <div className="chemical-filters">
            <input
              type="search"
              className="panel-select"
              aria-label="Sök kemikalie"
              placeholder="Sök namn, nummer, tillverkare eller batch"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
            />
            <select className="panel-select" aria-label="Visa" value={filter} onChange={(event) => setFilter(event.target.value)}>
              <option value="all">Alla ({data.length})</option>
              <option value="todo">Behöver åtgärd ({todo})</option>
              <option value="no_sheet">Saknar säkerhetsdatablad</option>
              <option value="expiry">Utgångna eller snart utgångna</option>
              {Object.entries(PICTOGRAMS).map(([code, name]) => (
                <option key={code} value={code}>
                  {name}
                </option>
              ))}
            </select>
            <select className="panel-select" aria-label="Lagerplats" value={place} onChange={(event) => setPlace(event.target.value)}>
              <option value="">Alla lagerplatser</option>
              {chemicalPlaces(data).map((each) => (
                <option key={each.id} value={each.id}>
                  {each.name}
                </option>
              ))}
            </select>
          </div>
          {visible.length === 0 ? (
            <p className="part-picker-hint">Ingen kemikalie passar sökningen.</p>
          ) : (
            <div className="data-table-wrap">
              <DataTable>
                <thead>
                  <tr>
                    <th>Produkt</th>
                    <th>Mängd</th>
                    <th>Faropiktogram</th>
                    <th>Bladets datum</th>
                    <th>Läge</th>
                  </tr>
                </thead>
                <tbody>
                  {visible.map((each) => (
                    <tr key={each.id}>
                      <td>
                        <button type="button" className="link-button" onClick={() => open(each.id)}>
                          {each.name}
                        </button>
                        <small className="part-row-description">
                          {each.article_number}
                          {each.manufacturer && ` · ${each.manufacturer}`}
                        </small>
                      </td>
                      <td>{formatQuantity(each.quantity, each.unit)}</td>
                      <td>
                        <Pictograms codes={each.pictograms} />
                      </td>
                      <td>{each.sheets[0]?.version_date ?? "–"}</td>
                      <td>
                        <Badges chemical={each} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            </div>
          )}
        </>
      )}
    </div>
  );
}

function AddChemical({
  parts,
  known,
  onClose,
  onAdded,
}: {
  parts: Part[];
  known: Chemical[];
  onClose: () => void;
  onAdded: (id: string) => void;
}) {
  const client = useApiClient();
  const [part, setPart] = useState<Part | null>(null);
  const [manufacturer, setManufacturer] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const taken = new Set(known.map((each) => each.part_id));

  async function save(event: FormEvent) {
    event.preventDefault();
    if (!part || busy) return;
    setBusy(true);
    setError("");
    try {
      const added = (await client.request(
        "/workshop/chemicals",
        json("POST", { part_id: part.id, manufacturer: manufacturer.trim() || null }),
      )) as Chemical;
      onAdded(added.id);
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte lägga till kemikalien."));
      setBusy(false);
    }
  }

  return (
    <form className="panel-card" onSubmit={save}>
      <h2>Lägg till kemikalie</h2>
      <p className="part-picker-hint">Välj artikeln. Saldo, plats, batcher och datum följer med från lagret.</p>
      <PartPicker parts={parts.filter((each) => !taken.has(each.id))} selectedPart={part} onSelect={setPart} />
      <div className="panel-form-grid">
        <label>
          Tillverkare
          <input
            className="panel-select"
            maxLength={255}
            value={manufacturer}
            placeholder="Valfritt"
            onChange={(event) => setManufacturer(event.target.value)}
          />
        </label>
      </div>
      {error && <div className="document-error">{error}</div>}
      <div className="row-actions">
        <button type="submit" className="button primary" disabled={!part || busy}>
          {busy ? "Sparar..." : "Lägg till"}
        </button>
        <button type="button" className="button ghost" onClick={onClose}>
          Avbryt
        </button>
      </div>
    </form>
  );
}

function ChemicalCard({
  chemical,
  currentUser,
  canManage,
  onClose,
}: {
  chemical: Chemical;
  currentUser: WorkshopUser;
  canManage: boolean;
  onClose: () => void;
}) {
  const client = useApiClient();
  const directory = useUserDirectory();
  const [form, setForm] = useState<"sheet" | "read" | "details" | "remove" | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const current = chemical.sheets[0];
  const read = chemical.sheets.find((each) => each.id === chemical.verified_sheet_id);
  const path = `/workshop/chemicals/${chemical.id}`;

  /** Sends a change; the page fetches the list again by itself. */
  async function send(to: string, init: RequestInit, failed: string): Promise<boolean> {
    setBusy(true);
    setError("");
    try {
      await client.request(to, init);
      setForm(null);
      return true;
    } catch (err) {
      setError(workshopErrorMessage(err, failed));
      return false;
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="chemical-card" aria-label={`Kemikalie ${chemical.name}`}>
      <button type="button" className="button ghost back" onClick={onClose}>
        <ArrowLeft size={16} aria-hidden="true" /> Alla kemikalier
      </button>
      <div className="part-card-title">
        <h2>{chemical.name}</h2>
        <Badges chemical={chemical} />
      </div>
      {error && <div className="document-error workshop-form-message">{error}</div>}

      <div className="chemical-columns">
        <div className="card">
          <h3>Faror och skydd</h3>
          {!read ? (
            <p className="part-picker-hint">
              {current
                ? "Ingen har skrivit in vad säkerhetsdatabladet säger. Öppna bladet och läs där."
                : "Säkerhetsdatablad saknas. Hämta det från tillverkaren eller leverantören. Appen kan inte säga något om farorna."}
            </p>
          ) : (
            <>
              {!readFromCurrent(chemical) && (
                <p className="workshop-warning">
                  Det här är från ett äldre blad ({read.version_date}). Ett nyare finns, så läs i det.
                </p>
              )}
              <dl className="part-card-facts">
                <dt>Faropiktogram</dt>
                <dd>
                  {chemical.pictograms.length ? <Pictograms codes={chemical.pictograms} /> : "Inga angivna"}
                </dd>
                <dt>Skyddsutrustning</dt>
                <dd className="as-written">{chemical.protective_equipment ?? "Inte angivet"}</dd>
                <dt>Förvaring</dt>
                <dd className="as-written">{chemical.storage_info ?? "Inte angivet"}</dd>
                <dt>Källa</dt>
                <dd>Säkerhetsdatablad {read.version_date}</dd>
                <dt>Läst av</dt>
                <dd>
                  {userLabel(chemical.verified_by, currentUser, directory)}, {formatDateTime(chemical.verified_at)}
                </dd>
              </dl>
            </>
          )}
          {canManage && current && form !== "read" && (
            <button type="button" className="button secondary" onClick={() => setForm("read")}>
              Skriv in från bladet
            </button>
          )}
          {form === "read" && current && (
            <ReadForm chemical={chemical} busy={busy} onCancel={() => setForm(null)} onSave={(body) => void send(`${path}/verify`, json("POST", body), "Kunde inte spara.")} />
          )}
        </div>

        <div className="card">
          <h3>Produkt och lager</h3>
          <dl className="part-card-facts">
            <dt>Artikelnummer</dt>
            <dd>{chemical.article_number}</dd>
            <dt>Tillverkare</dt>
            <dd>{chemical.manufacturer ?? "Inte angiven"}</dd>
            <dt>Mängd</dt>
            <dd>{formatQuantity(chemical.quantity, chemical.unit)}</dd>
            {chemical.places.map((each) => (
              <PlaceRow key={each.location_id} name={each.location} quantity={formatQuantity(each.quantity, chemical.unit)} />
            ))}
            <dt>Granska bladet</dt>
            <dd>{chemical.review_due ?? "Ingen påminnelse satt"}</dd>
            {chemical.notes && (
              <>
                <dt>Anteckning</dt>
                <dd className="as-written">{chemical.notes}</dd>
              </>
            )}
          </dl>
          {chemical.lots.length > 0 && (
            <div className="data-table-wrap">
              <DataTable>
                <thead>
                  <tr>
                    <th>Batch</th>
                    <th>Bäst före</th>
                    <th>Plats</th>
                    <th className="num">Mängd</th>
                  </tr>
                </thead>
                <tbody>
                  {chemical.lots.map((lot) => (
                    <tr key={`${lot.lot_id}-${lot.location}`}>
                      <td>{lot.number}</td>
                      <td>{lot.best_before ?? "–"}</td>
                      <td>{lot.location}</td>
                      <td className="num">{formatQuantity(lot.quantity, chemical.unit)}</td>
                    </tr>
                  ))}
                </tbody>
              </DataTable>
            </div>
          )}
          {canManage && form !== "details" && (
            <button type="button" className="button secondary" onClick={() => setForm("details")}>
              Ändra uppgifter
            </button>
          )}
          {form === "details" && (
            <DetailsForm chemical={chemical} busy={busy} onCancel={() => setForm(null)} onSave={(body) => void send(path, json("PATCH", body), "Kunde inte spara.")} />
          )}
        </div>
      </div>

      <div className="card">
        <h3>Säkerhetsdatablad</h3>
        {chemical.sheets.length === 0 ? (
          <p className="part-picker-hint">Inget blad är uppladdat.</p>
        ) : (
          <div className="data-table-wrap">
            <DataTable>
              <thead>
                <tr>
                  <th>Bladets datum</th>
                  <th>Hämtat från</th>
                  <th>Uppladdat</th>
                  <th>Fil</th>
                </tr>
              </thead>
              <tbody>
                {chemical.sheets.map((sheet, index) => (
                  <tr key={sheet.id}>
                    <td>
                      {sheet.version_date} {index === 0 && <span className="part-number-badge ok">Gäller</span>}
                    </td>
                    <td>{sheet.source}</td>
                    <td>
                      {formatDateTime(sheet.uploaded_at)}, {userLabel(sheet.uploaded_by, currentUser, directory)}
                    </td>
                    <td>
                      <DownloadButton
                        className="link-button"
                        fetchFile={() => client.request(`${path}/sheets/${sheet.id}`)}
                        fileName={sheet.file_name}
                      >
                        <Download size={15} aria-hidden="true" /> {sheet.file_name}
                      </DownloadButton>
                    </td>
                  </tr>
                ))}
              </tbody>
            </DataTable>
          </div>
        )}
        {canManage && form !== "sheet" && (
          <button type="button" className={current ? "button secondary" : "button primary"} onClick={() => setForm("sheet")}>
            {current ? "Ladda upp nyare blad" : "Ladda upp säkerhetsdatablad"}
          </button>
        )}
        {form === "sheet" && (
          <SheetForm
            busy={busy}
            onCancel={() => setForm(null)}
            onSave={(body) => void send(`${path}/sheets`, { method: "POST", body }, "Kunde inte ladda upp bladet.")}
          />
        )}
      </div>

      {canManage &&
        (form === "remove" ? (
          <div className="notice">
            Kemikalien försvinner ur registret. Artikeln, bladen och historiken finns kvar.{" "}
            <button
              type="button"
              className="button danger"
              disabled={busy}
              onClick={() =>
                void send(path, { method: "DELETE" }, "Kunde inte ta bort kemikalien.").then((done) => {
                  if (done) onClose();
                })
              }
            >
              Ja, ta bort ur registret
            </button>{" "}
            <button type="button" className="button ghost" onClick={() => setForm(null)}>
              Avbryt
            </button>
          </div>
        ) : (
          <button type="button" className="button ghost" onClick={() => setForm("remove")}>
            Ta bort ur registret
          </button>
        ))}
    </section>
  );
}

function PlaceRow({ name, quantity }: { name: string; quantity: string }) {
  return (
    <>
      <dt>Plats</dt>
      <dd>
        {name}: {quantity}
      </dd>
    </>
  );
}

function FormButtons({ busy, disabled, label, onCancel }: { busy: boolean; disabled?: boolean; label: string; onCancel: () => void }) {
  return (
    <div className="row-actions">
      <button type="submit" className="button primary" disabled={busy || disabled}>
        {busy ? "Sparar..." : label}
      </button>
      <button type="button" className="button ghost" onClick={onCancel}>
        Avbryt
      </button>
    </div>
  );
}

function ReadForm({
  chemical,
  busy,
  onCancel,
  onSave,
}: {
  chemical: Chemical;
  busy: boolean;
  onCancel: () => void;
  onSave: (body: unknown) => void;
}) {
  // What an older sheet said is not carried over: it has to be read again.
  const same = readFromCurrent(chemical);
  const [codes, setCodes] = useState<string[]>(same ? chemical.pictograms : []);
  const [protection, setProtection] = useState(same ? (chemical.protective_equipment ?? "") : "");
  const [storage, setStorage] = useState(same ? (chemical.storage_info ?? "") : "");
  const [review, setReview] = useState(chemical.review_due && chemical.review_due > todayIso() ? chemical.review_due : addDays(todayIso(), 365));
  const [checked, setChecked] = useState(false);
  return (
    <form
      className="chemical-form"
      onSubmit={(event) => {
        event.preventDefault();
        onSave({
          sheet_id: chemical.current_sheet_id,
          pictograms: codes,
          protective_equipment: protection.trim() || null,
          storage_info: storage.trim() || null,
          review_due: review || null,
        });
      }}
    >
      <p className="part-picker-hint">
        Öppna bladet från {chemical.sheets[0]?.version_date} och skriv av det som står. Piktogrammen finns oftast i avsnitt 2,
        förvaringen i avsnitt 7 och skyddsutrustningen i avsnitt 8.
      </p>
      <fieldset>
        <legend>Faropiktogram i bladet</legend>
        {Object.entries(PICTOGRAMS).map(([code, name]) => (
          <label key={code} className="checkbox-label">
            <input
              type="checkbox"
              checked={codes.includes(code)}
              onChange={(event) => setCodes(event.target.checked ? [...codes, code] : codes.filter((each) => each !== code))}
            />
            {name} <small>{code}</small>
          </label>
        ))}
      </fieldset>
      <label>
        Skyddsutrustning
        <textarea className="panel-select" rows={3} maxLength={4000} value={protection} onChange={(event) => setProtection(event.target.value)} />
      </label>
      <label>
        Förvaring
        <textarea className="panel-select" rows={3} maxLength={4000} value={storage} onChange={(event) => setStorage(event.target.value)} />
      </label>
      <label>
        Påminn om att granska bladet
        <input type="date" className="panel-select" value={review} onChange={(event) => setReview(event.target.value)} />
      </label>
      <label className="checkbox-label">
        <input type="checkbox" checked={checked} onChange={(event) => setChecked(event.target.checked)} />
        Jag har läst bladet och uppgifterna stämmer med det
      </label>
      <FormButtons busy={busy} disabled={!checked} label="Spara" onCancel={onCancel} />
    </form>
  );
}

function DetailsForm({
  chemical,
  busy,
  onCancel,
  onSave,
}: {
  chemical: Chemical;
  busy: boolean;
  onCancel: () => void;
  onSave: (body: unknown) => void;
}) {
  const [manufacturer, setManufacturer] = useState(chemical.manufacturer ?? "");
  const [review, setReview] = useState(chemical.review_due ?? "");
  const [notes, setNotes] = useState(chemical.notes ?? "");
  return (
    <form
      className="chemical-form"
      onSubmit={(event) => {
        event.preventDefault();
        onSave({ manufacturer: manufacturer.trim() || null, review_due: review || null, notes: notes.trim() || null });
      }}
    >
      <label>
        Tillverkare
        <input className="panel-select" maxLength={255} value={manufacturer} onChange={(event) => setManufacturer(event.target.value)} />
      </label>
      <label>
        Påminn om att granska bladet
        <input type="date" className="panel-select" value={review} onChange={(event) => setReview(event.target.value)} />
      </label>
      <label>
        Anteckning
        <textarea className="panel-select" rows={3} maxLength={4000} value={notes} onChange={(event) => setNotes(event.target.value)} />
      </label>
      <FormButtons busy={busy} label="Spara" onCancel={onCancel} />
    </form>
  );
}

function SheetForm({ busy, onCancel, onSave }: { busy: boolean; onCancel: () => void; onSave: (body: FormData) => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [date, setDate] = useState("");
  const [source, setSource] = useState("");
  return (
    <form
      className="chemical-form"
      onSubmit={(event) => {
        event.preventDefault();
        if (!file) return;
        const form = new FormData();
        form.append("file", file);
        form.append("version_date", date);
        form.append("source", source.trim());
        onSave(form);
      }}
    >
      <p className="part-picker-hint">Använd bara blad från tillverkaren eller leverantören. Äldre blad sparas i historiken.</p>
      <label>
        Säkerhetsdatablad (PDF, högst 20 MB)
        <input type="file" accept="application/pdf,.pdf" onChange={(event) => setFile(event.target.files?.[0] ?? null)} />
      </label>
      <label>
        Datum som står i bladet
        <input type="date" className="panel-select" value={date} max={todayIso()} onChange={(event) => setDate(event.target.value)} />
      </label>
      <label>
        Hämtat från
        <input
          className="panel-select"
          maxLength={300}
          value={source}
          placeholder="Till exempel tillverkarens webbplats"
          onChange={(event) => setSource(event.target.value)}
        />
      </label>
      <FormButtons busy={busy} disabled={!file || !date || !source.trim()} label="Ladda upp" onCancel={onCancel} />
    </form>
  );
}

export default ChemicalsTab;
