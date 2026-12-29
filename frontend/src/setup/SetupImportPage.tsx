import { useRef, useState, type DragEvent } from "react";
import { Link, useSearchParams } from "react-router";
import { CheckCircle2, Download, FileSpreadsheet } from "lucide-react";
import ControlTable from "./ControlTable";
import { PATHS, setupPath, warehousePath } from "../app/navigation";
import { useApiQuery } from "../api/query";
import { formatDateTime, personName } from "../shared/utils";
import { saveFile } from "../shared/download";
import { workshopErrorMessage } from "../shared/messages";
import type { UserRole } from "../shared/roles";
import type { ApiRequest, Supplier } from "../shared/types";
import {
  ENTITY_HINTS,
  ENTITY_LABELS,
  NO_CHOICES,
  SETUP_FIELDS,
  SYSTEM_LABELS,
  TEMPLATE_NAMES,
  changeText,
  checkStillValid,
  cleanMapping,
  entitiesFor,
  exampleValue,
  fieldLabel,
  guessedFromValues,
  keptChoices,
  recognisedText,
  mappingProblems,
  priceFileLines,
  problemReportCsv,
  problemText,
  resultDetails,
  resultSummary,
  templateCsv,
  whollyDone,
  type Choices,
  type FileDescription,
  type Mapping,
  type PriceFileInfo,
  type SetupEntity,
  type SetupProblem,
  type SetupResult,
  type SetupSystem,
} from "./setupImport";

const BASE = "/workshop/setup-import";
// The server's limits (MAX_FILE_BYTES in setup_import.py).
const MAX_BYTES = 50 * 1024 * 1024;
// From this size the page says that reading can take a while.
const LARGE_BYTES = 3 * 1024 * 1024;

type Props = { apiRequest: ApiRequest; role: UserRole };

type Checked = { file: File; entity: SetupEntity; mapping: Mapping; choices: Choices; result: SetupResult };

/** The rest of a price file: what it says about articles nothing is
 * changed on. */
function PriceFile({ info }: { info: PriceFileInfo }) {
  return (
    <div className="setup-warnings">
      {priceFileLines(info).map((line) => (
        <p key={line}>{line}</p>
      ))}
      {info.not_in_file_examples.length > 0 && (
        <details>
          <summary>Era artiklar som inte finns i filen</summary>
          <ul>
            {info.not_in_file_examples.map((part) => (
              <li key={part.article_number}>
                {part.article_number} {part.name} (lev. nr {part.number})
              </li>
            ))}
          </ul>
          {info.not_in_file > info.not_in_file_examples.length && (
            <p className="muted">Och {info.not_in_file - info.not_in_file_examples.length} till.</p>
          )}
        </details>
      )}
      {info.not_ours_examples.length > 0 && (
        <details>
          <summary>Artiklar i filen som ni inte har</summary>
          <ul>
            {info.not_ours_examples.map((part) => (
              <li key={part.row}>
                {part.number} {part.name}
              </li>
            ))}
          </ul>
          {info.not_ours > info.not_ours_examples.length && (
            <p className="muted">Och {info.not_ours - info.not_ours_examples.length} till.</p>
          )}
        </details>
      )}
    </div>
  );
}

// An error a new value can mend here: one row, in a column of the file.
function fixable(problem: SetupProblem, mapping: Mapping): boolean {
  return Boolean(problem.row && problem.field && mapping[problem.field]);
}

const DONE_LINKS: Record<SetupEntity, { to: string; label: string }> = {
  parts: { to: warehousePath("parts"), label: "Till artiklarna" },
  customers: { to: PATHS.registry, label: "Till kundlistan" },
  machines: { to: PATHS.machines, label: "Till maskinerna" },
  prices: { to: warehousePath("parts"), label: "Till artiklarna" },
};

// Läs in fil: the company's articles with balances, its customers
// and machines, read from an Excel or CSV file in three steps. The app
// suggests the columns and checks the whole file before anything is saved.
function SetupImportPage({ apiRequest, role }: Props) {
  const allowed = entitiesFor(role);
  const [params] = useSearchParams();
  const asked = params.get("lista") as SetupEntity | null;
  const [file, setFile] = useState<File | null>(null);
  const [description, setDescription] = useState<FileDescription | null>(null);
  const [entity, setEntity] = useState<SetupEntity>(asked && allowed.includes(asked) ? asked : (allowed[0] ?? "parts"));
  const [mapping, setMapping] = useState<Mapping>({});
  const [checked, setChecked] = useState<Checked | null>(null);
  const [saved, setSaved] = useState<SetupResult | null>(null);
  const [busy, setBusy] = useState<"" | "read" | "check" | "save">("");
  const [error, setError] = useState("");
  const [dragging, setDragging] = useState(false);
  const [choices, setChoices] = useState<Choices>(NO_CHOICES);
  // Corrections being typed, by "row:field", until they are used.
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  // Whose price file it is.
  const [supplierId, setSupplierId] = useState("");
  const suppliers = useApiQuery<Supplier[]>(allowed.includes("prices") ? "/workshop/suppliers" : null).data ?? [];
  const [system, setSystem] = useState<SetupSystem>("other");
  const [again, setAgain] = useState(false);
  const [moreFields, setMoreFields] = useState(false);
  const [readingLarge, setReadingLarge] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  // Only the answer to the latest check is shown.
  const latest = useRef(0);
  // The check on its way to the server. A new choice waits for it, and
  // only the latest choice is sent: a large file takes a while to check.
  const running = useRef<Promise<void>>(Promise.resolve());

  async function check(nextFile: File, nextEntity: SetupEntity, nextMapping: Mapping, nextChoices: Choices, nextSupplier = supplierId) {
    const id = ++latest.current;
    if (mappingProblems(nextEntity, nextMapping).length || (nextEntity === "prices" && !nextSupplier)) {
      setBusy("");
      return;
    }
    setBusy("check");
    setError("");
    await running.current;
    if (id !== latest.current) return;
    running.current = sendCheck(id, nextFile, nextEntity, nextMapping, nextChoices, nextSupplier);
    await running.current;
  }

  function formFor(of: File, list: SetupEntity, columns: Mapping, chosen: Choices, from = supplierId): FormData {
    const form = new FormData();
    form.append("file", of);
    form.append("entity", list);
    form.append("mapping", JSON.stringify(cleanMapping(list, columns)));
    form.append("exclude", JSON.stringify(chosen.exclude));
    form.append("corrections", JSON.stringify(chosen.corrections));
    if (list === "prices") form.append("supplier_id", from);
    return form;
  }

  async function sendCheck(id: number, nextFile: File, nextEntity: SetupEntity, nextMapping: Mapping, nextChoices: Choices, nextSupplier: string) {
    try {
      const form = formFor(nextFile, nextEntity, nextMapping, nextChoices, nextSupplier);
      const result = (await apiRequest(`${BASE}/check`, { method: "POST", body: form, queue: false })) as SetupResult;
      if (id === latest.current) {
        setChecked({ file: nextFile, entity: nextEntity, mapping: nextMapping, choices: nextChoices, result });
        setDrafts({});
      }
    } catch (err) {
      if (id === latest.current) setError(workshopErrorMessage(err, "Kunde inte kontrollera filen."));
    } finally {
      if (id === latest.current) setBusy("");
    }
  }

  async function choose(next: File | undefined) {
    if (!next) return;
    latest.current++;
    setSaved(null);
    setChecked(null);
    setError("");
    if (next.size > MAX_BYTES) {
      setError("Filen är större än 50 MB. Dela upp den i flera filer.");
      return;
    }
    setBusy("read");
    setReadingLarge(next.size > LARGE_BYTES);
    try {
      const form = new FormData();
      form.append("file", next);
      const read = (await apiRequest(`${BASE}/read`, { method: "POST", body: form, queue: false })) as FileDescription;
      const nextEntity = asked && allowed.includes(asked) ? asked : read.entity;
      setFile(next);
      setDescription(read);
      setEntity(nextEntity);
      setMapping(read.suggestions[nextEntity]);
      setChoices(NO_CHOICES);
      setAgain(false);
      setMoreFields(false);
      setSystem(read.source ?? "other");
      setBusy("");
      await check(next, nextEntity, read.suggestions[nextEntity], NO_CHOICES);
    } catch (err) {
      setBusy("");
      setFile(null);
      setDescription(null);
      setError(workshopErrorMessage(err, "Kunde inte läsa filen."));
    } finally {
      if (input.current) input.current.value = "";
    }
  }

  function pickEntity(next: SetupEntity) {
    if (!description || !file) return;
    const nextMapping = description.suggestions[next];
    setEntity(next);
    setMapping(nextMapping);
    setChoices(NO_CHOICES);
    setAgain(false);
    setSaved(null);
    void check(file, next, nextMapping, NO_CHOICES);
  }

  function pickSupplier(next: string) {
    setSupplierId(next);
    setChecked(null);
    setSaved(null);
    if (file) void check(file, entity, mapping, choices, next);
  }

  function pickColumn(field: string, column: string) {
    const next = { ...mapping, [field]: column || null };
    const kept = keptChoices(choices, next);
    setMapping(next);
    setChoices(kept);
    setSaved(null);
    if (file) void check(file, entity, next, kept);
  }

  function pickChoices(next: Choices) {
    setChoices(next);
    if (file) void check(file, entity, mapping, next);
  }

  function skipErrors(rows: number[]) {
    pickChoices({ ...choices, exclude: [...new Set([...choices.exclude, ...rows])].sort((a, b) => a - b) });
  }

  function useDrafts() {
    const corrections = { ...choices.corrections };
    for (const [key, value] of Object.entries(drafts)) {
      const at = key.indexOf(":");
      const row = Number(key.slice(0, at));
      corrections[row] = { ...corrections[row], [key.slice(at + 1)]: value };
    }
    pickChoices({ ...choices, corrections });
  }

  // The page shows the first errors; the report has all of them.
  async function downloadProblems() {
    if (!file) return;
    setError("");
    try {
      const form = formFor(file, entity, mapping, choices);
      form.append("all_problems", "true");
      const all = (await apiRequest(`${BASE}/check`, { method: "POST", body: form, queue: false })) as SetupResult;
      saveFile(new Blob([problemReportCsv(entity, all)], { type: "text/csv;charset=utf-8" }), "felrapport.csv");
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte göra felrapporten."));
    }
  }

  async function save() {
    if (!file) return;
    setBusy("save");
    setError("");
    try {
      const form = formFor(file, entity, mapping, choices);
      form.append("system", system);
      form.append("again", String(again));
      const result = (await apiRequest(`${BASE}/save`, { method: "POST", body: form, queue: false })) as SetupResult;
      if (result.saved) {
        setSaved(result);
        setChecked(null);
        setFile(null);
        setDescription(null);
      } else {
        setChecked({ file, entity, mapping, choices, result });
      }
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte lägga in filen."));
    } finally {
      setBusy("");
    }
  }

  function reading(doing: string) {
    return readingLarge ? `${doing}, det kan ta någon minut...` : `${doing}...`;
  }

  function drop(event: DragEvent) {
    event.preventDefault();
    setDragging(false);
    void choose(event.dataTransfer.files[0]);
  }

  const problems = description ? mappingProblems(entity, mapping) : [];
  const current = checkStillValid(checked, file, entity, mapping) && checked?.choices === choices ? checked?.result ?? null : null;
  const toSave = current ? current.created + current.updated : 0;
  // Fields few lists have are folded away unless the file has them.
  const shownFields = SETUP_FIELDS[entity].filter((field) => !field.extra || moreFields || mapping[field.name]);
  const hiddenFields = SETUP_FIELDS[entity].length - shownFields.length;
  const needsSupplier = entity === "prices" && !supplierId;
  const noun = ENTITY_LABELS[entity].noun;

  return (
    <>
      <p className="muted setup-intro">
        Läs in era artiklar med saldo, era kunder och deras maskiner från en Excel- eller CSV-fil, till exempel en
        export från Winbas, Pyramid eller en egen lista. Appen känner själv igen kolumnerna, även utan bra rubriker, och
        visar vad som händer innan något sparas.
      </p>

      {saved && (
        <section className="job-card setup-done" role="status">
          <CheckCircle2 size={28} aria-hidden="true" />
          <div>
            <h2>{saved.control && !whollyDone(saved.control) ? "Inläst med skillnader." : "Klart!"} {resultSummary(saved)}</h2>
            {resultDetails(saved).map((line) => (
              <p key={line}>{line}</p>
            ))}
            {saved.control && <ControlTable control={saved.control} />}
            <div className="job-actions">
              <Link className="button primary" to={DONE_LINKS[saved.entity].to}>
                {DONE_LINKS[saved.entity].label}
              </Link>
              <button type="button" onClick={() => input.current?.click()}>
                Läs in en fil till
              </button>
              <Link to={setupPath("history")}>Historik och ångra</Link>
            </div>
          </div>
        </section>
      )}

      <section className="job-card">
        <h2>1. Välj fil</h2>
        <label
          className={`setup-drop${dragging ? " dragging" : ""}`}
          onDragOver={(event) => {
            event.preventDefault();
            setDragging(true);
          }}
          onDragLeave={() => setDragging(false)}
          onDrop={drop}
        >
          <FileSpreadsheet size={32} aria-hidden="true" />
          {file && description ? (
            <span>
              <strong>{file.name}</strong>
              <span className="muted">
                {description.kind === "xlsx" ? `Excel${description.sheet ? `, bladet ${description.sheet}` : ""}` : "CSV"} ·{" "}
                {description.rows.toLocaleString("sv-SE")} rader · {description.headers.length} kolumner
              </span>
              <span className="setup-drop-action">Byt fil</span>
            </span>
          ) : (
            <span>
              <strong>{busy === "read" ? reading("Läser filen") : "Välj en fil eller dra hit den"}</strong>
              <span className="muted">
                Excel (.xlsx) eller CSV, högst 50 MB och 50 000 rader. Exporten från Winbas eller Pyramid går bra som den är.
              </span>
            </span>
          )}
          <input
            ref={input}
            type="file"
            accept=".xlsx,.csv,.txt,.tsv,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            aria-label="Välj fil"
            onChange={(event) => void choose(event.target.files?.[0])}
          />
        </label>
        <p className="job-note setup-templates">
          Ingen fil? Ladda ner en mall, fyll i den i Excel och läs in den:{" "}
          {allowed.map((each) => (
            <a
              key={each}
              href={`data:text/csv;charset=utf-8,${encodeURIComponent(templateCsv(each))}`}
              download={TEMPLATE_NAMES[each]}
            >
              <Download size={14} aria-hidden="true" /> {ENTITY_LABELS[each].short}
            </a>
          ))}
        </p>
        {error && (
          <p className="job-error-text" role="alert">
            {error}
          </p>
        )}
      </section>

      {description && file && (
        <section className="job-card">
          <h2>2. Vad innehåller filen?</h2>
          {allowed.length > 1 && (
            <div className="segmented" role="radiogroup" aria-label="Vad filen innehåller">
              {allowed.map((each) => (
                <label key={each} className={entity === each ? "selected" : ""}>
                  <input type="radio" name="setup-entity" checked={entity === each} onChange={() => pickEntity(each)} />
                  {ENTITY_LABELS[each].title}
                </label>
              ))}
            </div>
          )}
          {recognisedText(description, entity) && (
            <p className="job-note setup-recognised" role="status">
              <CheckCircle2 size={16} aria-hidden="true" /> {recognisedText(description, entity)}
            </p>
          )}
          <p className="job-note">{ENTITY_HINTS[entity]}</p>
          {entity === "prices" && (
            <label className="setup-system">
              Vilken leverantörs prisfil?
              <select value={supplierId} onChange={(event) => pickSupplier(event.target.value)}>
                <option value="">Välj leverantör</option>
                {suppliers.map((supplier) => (
                  <option key={supplier.id} value={supplier.id}>
                    {supplier.name}
                  </option>
                ))}
              </select>
              {suppliers.length === 0 && <small className="muted">Lägg upp leverantören under Lager, Inköp först.</small>}
            </label>
          )}
          <div className="setup-mapping" role="table" aria-label="Kolumner">
            <div className="setup-mapping-head" role="row">
              <span role="columnheader">I appen</span>
              <span role="columnheader">Kolumn i filen</span>
              <span role="columnheader">Första värdet</span>
            </div>
            {shownFields.map((field) => {
              const column = mapping[field.name] ?? "";
              return (
                <div key={field.name} className={`setup-mapping-row${column ? " chosen" : ""}`} role="row">
                  <span role="cell" className="setup-field">
                    <strong>
                      {field.label}
                      {field.required && <span className="required-mark"> *</span>}
                    </strong>
                    {field.hint && <small className="muted">{field.hint}</small>}
                    {guessedFromValues(description, entity, field.name, mapping) && (
                      <small className="setup-guessed">Gissad utifrån innehållet</small>
                    )}
                  </span>
                  <span role="cell">
                    <select
                      aria-label={field.label}
                      value={column}
                      onChange={(event) => pickColumn(field.name, event.target.value)}
                    >
                      <option value="">Används inte</option>
                      {description.headers.map((header) => (
                        <option key={header} value={header}>
                          {header}
                        </option>
                      ))}
                    </select>
                  </span>
                  <span role="cell" className="setup-example">
                    {exampleValue(description, column) || <span className="muted">–</span>}
                  </span>
                </div>
              );
            })}
          </div>
          {hiddenFields > 0 && (
            <button type="button" className="button secondary setup-more" onClick={() => setMoreFields(true)}>
              Visa {hiddenFields} fält till
            </button>
          )}
          {entity !== "prices" && <label className="setup-system">
            Varifrån kommer filen?
            <select value={system} onChange={(event) => setSystem(event.target.value as SetupSystem)}>
              {(Object.keys(SYSTEM_LABELS) as SetupSystem[]).map((each) => (
                <option key={each} value={each}>
                  {SYSTEM_LABELS[each]}
                </option>
              ))}
            </select>
          </label>}
          {problems.length > 0 && (
            <ul className="setup-problems">
              {problems.map((problem) => (
                <li key={problem}>{problem}</li>
              ))}
            </ul>
          )}
        </section>
      )}

      {description && file && (
        <section className="job-card">
          <h2>3. Kontrollera och lägg in</h2>
          {busy === "check" && <p className="muted">{reading("Kontrollerar filen")}</p>}
          {!current && busy !== "check" && problems.length === 0 && !needsSupplier && (
            <button type="button" onClick={() => void check(file, entity, mapping, choices)}>
              Kontrollera filen
            </button>
          )}
          {problems.length > 0 && <p className="muted">Välj kolumnerna ovan först.</p>}
          {problems.length === 0 && needsSupplier && <p className="muted">Välj leverantören ovan först.</p>}
          {current && (
            <div className="setup-result" aria-live="polite">
              <p className="setup-summary">
                <strong>{resultSummary(current)}</strong>
              </p>
              {resultDetails(current).map((line) => (
                <p key={line} className="job-note">
                  {line}
                </p>
              ))}
              {current.prices && <PriceFile info={current.prices} />}
              {current.errors > 0 && (
                <div className="setup-errors" role="alert">
                  <p>
                    <strong>
                      {current.errors.toLocaleString("sv-SE")} {current.errors === 1 ? "rad behöver" : "rader behöver"} rättas.
                    </strong>{" "}
                    Inget sparas förrän de är rättade eller överhoppade. Rätta här, i filen, eller välj en annan kolumn ovan.
                  </p>
                  <ul>
                    {current.problems.map((problem, index) => (
                      <li key={index}>
                        {problemText(entity, problem)}
                        {fixable(problem, mapping) && (
                          <input
                            aria-label={`Nytt värde på rad ${problem.row}, ${fieldLabel(entity, problem.field)}`}
                            placeholder="Nytt värde"
                            value={drafts[`${problem.row}:${problem.field}`] ?? ""}
                            onChange={(event) => setDrafts({ ...drafts, [`${problem.row}:${problem.field}`]: event.target.value })}
                          />
                        )}
                      </li>
                    ))}
                  </ul>
                  {current.errors > current.problems.length && (
                    <p className="muted">Och {current.errors - current.problems.length} till.</p>
                  )}
                  <div className="job-actions">
                    {Object.keys(drafts).length > 0 && (
                      <button type="button" className="button primary" disabled={busy !== ""} onClick={useDrafts}>
                        Använd rättelserna
                      </button>
                    )}
                    {current.error_rows.length > 0 && (
                      <button type="button" disabled={busy !== ""} onClick={() => skipErrors(current.error_rows)}>
                        Hoppa över {current.error_rows.length.toLocaleString("sv-SE")} {current.error_rows.length === 1 ? "rad" : "rader"} med fel
                      </button>
                    )}
                    <button type="button" className="button secondary" onClick={() => void downloadProblems()}>
                      Ladda ner felrapport
                    </button>
                  </div>
                </div>
              )}
              {current.warning_count > 0 && (
                <details className="setup-warnings">
                  <summary>
                    {current.warning_count.toLocaleString("sv-SE")} {current.warning_count === 1 ? "sak" : "saker"} att titta på. De hindrar inte
                    importen.
                  </summary>
                  <ul>
                    {current.warnings.map((warning, index) => (
                      <li key={index}>{problemText(entity, warning)}</li>
                    ))}
                  </ul>
                  {current.warning_count > current.warnings.length && (
                    <p className="muted">Och {current.warning_count - current.warnings.length} till, i felrapporten.</p>
                  )}
                  {current.errors === 0 && (
                    <button type="button" className="button secondary" onClick={() => void downloadProblems()}>
                      Ladda ner felrapport
                    </button>
                  )}
                </details>
              )}
              {current.already_imported && (
                <label className="setup-again">
                  <input type="checkbox" checked={again} onChange={(event) => setAgain(event.target.checked)} />
                  <span>
                    <strong>Filen lästes in {formatDateTime(current.already_imported.created_at)}</strong>
                    {current.already_imported.created_by && ` av ${personName(current.already_imported.created_by)}`}. Kryssa i om den
                    ska läsas in igen.
                  </span>
                </label>
              )}
              {current.examples.length > 0 && (
                <details className="setup-examples" open={current.errors === 0}>
                  <summary>
                    Det här ändras{current.created + current.updated > current.examples.length ? " (de första raderna)" : ""}
                  </summary>
                  <ul>
                    {current.examples.map((change) => (
                      <li key={change.row}>
                        <span className={`status-pill ${change.action === "created" ? "success" : "info"}`}>
                          {change.action === "created" ? "Ny" : "Ändras"}
                        </span>{" "}
                        <strong>{[change.key, change.name].filter(Boolean).join(" ")}</strong>
                        {change.owner && <span className="muted"> · {change.owner}</span>}
                        <small className="muted setup-change">{changeText(entity, change)}</small>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
              <div className="job-actions">
                <button
                  type="button"
                  className="button primary"
                  disabled={busy !== "" || current.errors > 0 || toSave === 0 || (current.already_imported !== null && !again)}
                  onClick={() => void save()}
                >
                  {busy === "save"
                    ? reading("Lägger in")
                    : toSave === 0
                      ? "Inget att lägga in"
                      : `${entity === "prices" ? "Godkänn och uppdatera" : "Lägg in"} ${toSave.toLocaleString("sv-SE")} ${toSave === 1 ? noun[0] : noun[1]}`}
                </button>
              </div>
            </div>
          )}
        </section>
      )}
    </>
  );
}

export default SetupImportPage;
