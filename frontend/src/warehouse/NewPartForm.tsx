import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { partPath } from "../app/navigation";
import type { Part, PartBarcodeCreate, PartCreate, StockLocation, Tracking } from "../shared/types";
import { workshopErrorMessage } from "../shared/messages";
import { formatQuantity, quantityProblem } from "../shared/quantities";
import { defaultLocation, locationLabel } from "../shared/locations";
import { TRACKING_LABELS } from "../shared/lots";
import { guessSymbology } from "./barcodes";
import LocationSelect from "./LocationSelect";
import { COMMON_UNITS, EMPTY_DRAFT, draftProblems, partCreate, type PartDraft } from "./partForm";
import { sameName, takenBy, takenText } from "./partList";

type Props = {
  parts: Part[];
  locations: StockLocation[];
  onCreate: (data: PartCreate) => Promise<Part>;
  onAddBarcode: (partId: string, data: PartBarcodeCreate) => Promise<void>;
  onClose: () => void;
};

/** A new article: what it is, where it is kept, and what it costs. A
 * number, code or name that is taken shows before anything is saved. */
function NewPartForm({ parts, locations, onCreate, onAddBarcode, onClose }: Props) {
  const [articleNumber, setArticleNumber] = useState("");
  const [barcode, setBarcode] = useState("");
  const [draft, setDraft] = useState<PartDraft>(EMPTY_DRAFT);
  const [initialStock, setInitialStock] = useState("0");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [created, setCreated] = useState<{ part: Part; text: string } | null>(null);

  const change = (fields: Partial<PartDraft>) => setDraft({ ...draft, ...fields });
  const unitInfo = { unit: draft.unit.trim() || "st", whole_units: !draft.decimals };
  const tracked = draft.tracking !== "none";
  const request = partCreate(draft, articleNumber, tracked ? "0" : initialStock);
  const problems = [
    ...(draft.name || articleNumber ? draftProblems(draft) : []),
    tracked ? "" : quantityProblem(initialStock, unitInfo, true),
  ].filter(Boolean);
  const numberTaken = takenBy(parts, articleNumber);
  const codeTaken = takenBy(parts, barcode);
  const twin = numberTaken ? null : sameName(parts, draft.name);
  const standard = defaultLocation(locations);

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!request || saving || numberTaken || codeTaken) return;
    setSaving(true);
    setError("");
    setCreated(null);
    try {
      const part = await onCreate(request);
      const place = locations.find((location) => location.id === request.default_location_id) ?? standard;
      setCreated({
        part,
        text:
          request.tracking !== "none"
            ? `Artikel ${request.article_number} skapades. Saldot läggs in med en inleverans som anger ${
                request.tracking === "serial" ? "serienumren" : "batchnumret"
              }.`
            : `Artikel ${request.article_number} skapades med saldo ${formatQuantity(request.initial_stock, request.unit)}${
                place ? ` på ${locationLabel(place)}` : ""
              }.`,
      });
      const code = barcode.trim();
      setArticleNumber("");
      setBarcode("");
      setDraft(EMPTY_DRAFT);
      setInitialStock("0");
      if (code) {
        await onAddBarcode(part.id, { code, symbology: guessSymbology(code), package: null, factor: 1 }).catch((err: unknown) =>
          setError(
            `Artikeln finns nu, men streckkoden ${code} sparades inte. ${workshopErrorMessage(err, "Lägg till den på artikelkortet.")}`,
          ),
        );
      }
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte skapa artikeln."));
    } finally {
      setSaving(false);
    }
  }

  return (
    <form className="new-part" onSubmit={submit} aria-label="Ny artikel">
      <div className="wh-card-head">
        <h2>Ny artikel</h2>
        <button type="button" className="button ghost" onClick={onClose}>
          Stäng
        </button>
      </div>

      <fieldset disabled={saving}>
        <legend>Vad är det?</legend>
        <div className="panel-form-grid">
          <label>
            Artikelnummer
            <input
              className="panel-select"
              value={articleNumber}
              maxLength={100}
              aria-invalid={numberTaken !== null}
              onChange={(event) => setArticleNumber(event.target.value)}
              required
            />
          </label>
          <label>
            Namn
            <input
              className="panel-select"
              value={draft.name}
              maxLength={255}
              onChange={(event) => change({ name: event.target.value })}
              required
            />
          </label>
          <label>
            Streckkod (valfri)
            <input
              className="panel-select"
              value={barcode}
              maxLength={100}
              autoComplete="off"
              aria-invalid={codeTaken !== null}
              onChange={(event) => setBarcode(event.target.value)}
              // A hand scanner ends with Enter: that must not send the form.
              onKeyDown={(event) => {
                if (event.key === "Enter") event.preventDefault();
              }}
            />
          </label>
          <label>
            Beskrivning (valfri)
            <input
              className="panel-select"
              value={draft.description}
              onChange={(event) => change({ description: event.target.value })}
            />
          </label>
          <label>
            Enhet
            <input
              className="panel-select"
              value={draft.unit}
              maxLength={10}
              list="new-part-units"
              onChange={(event) => change({ unit: event.target.value })}
            />
          </label>
          <label className="checkbox-label">
            <input type="checkbox" checked={draft.decimals} onChange={(event) => change({ decimals: event.target.checked })} />
            Säljs i delar av enheten (t.ex. 2,5 l)
          </label>
        </div>
        {[numberTaken && { typed: articleNumber, taken: numberTaken }, codeTaken && { typed: barcode, taken: codeTaken }].map(
          (each) =>
            each && (
              <div className="workshop-warning" role="alert" key={each.typed}>
                {takenText(each.typed, each.taken)} <Link to={partPath(each.taken.part.id)}>Öppna artikeln</Link>
              </div>
            ),
        )}
        {twin && (
          <p className="part-picker-hint">
            Det finns redan en artikel med samma namn: <Link to={partPath(twin.id)}>{twin.article_number} {twin.name}</Link>
          </p>
        )}
      </fieldset>

      <fieldset disabled={saving}>
        <legend>Var ligger den, och hur många?</legend>
        <div className="panel-form-grid">
          <label>
            Plats
            <LocationSelect
              locations={locations}
              value={draft.locationId}
              emptyLabel={`Standardplatsen${standard ? ` (${locationLabel(standard)})` : ""}`}
              onChange={(locationId) => change({ locationId })}
            />
          </label>
          {!tracked && (
            <label>
              Startsaldo ({unitInfo.unit})
              <input
                className="panel-select"
                inputMode="decimal"
                value={initialStock}
                onChange={(event) => setInitialStock(event.target.value)}
              />
            </label>
          )}
          <label>
            Miniminivå (valfri)
            <input
              className="panel-select"
              inputMode="decimal"
              value={draft.minLevel}
              onChange={(event) => change({ minLevel: event.target.value })}
            />
          </label>
          <label>
            Spårning
            <select
              className="panel-select"
              value={draft.tracking}
              onChange={(event) => {
                const tracking = event.target.value as Tracking;
                change({ tracking, bestBefore: tracking === "none" ? false : draft.bestBefore });
              }}
            >
              {(Object.keys(TRACKING_LABELS) as Tracking[]).map((tracking) => (
                <option key={tracking} value={tracking}>
                  {TRACKING_LABELS[tracking]}
                </option>
              ))}
            </select>
          </label>
          {tracked && (
            <label className="checkbox-label">
              <input
                type="checkbox"
                checked={draft.bestBefore}
                onChange={(event) => change({ bestBefore: event.target.checked })}
              />
              Bäst före-datum krävs vid inleverans
            </label>
          )}
        </div>
        {tracked && (
          <p className="part-picker-hint">
            Saldot läggs in med en inleverans som anger {draft.tracking === "serial" ? "serienumren" : "batchnumret"}.
          </p>
        )}
      </fieldset>

      <fieldset disabled={saving}>
        <legend>Vad kostar den?</legend>
        <div className="panel-form-grid">
          <label>
            Försäljningspris (kr, exkl. moms)
            <input
              className="panel-select"
              inputMode="decimal"
              value={draft.unitPrice}
              onChange={(event) => change({ unitPrice: event.target.value })}
            />
          </label>
          <label>
            Inköpspris (valfritt)
            <input
              className="panel-select"
              inputMode="decimal"
              value={draft.purchasePrice}
              onChange={(event) => change({ purchasePrice: event.target.value })}
            />
          </label>
        </div>
      </fieldset>
      <datalist id="new-part-units">
        {COMMON_UNITS.map((unit) => (
          <option key={unit} value={unit} />
        ))}
      </datalist>

      {problems.length > 0 && <div className="workshop-warning">{problems.join(" ")}</div>}
      {created && (
        <div className="workshop-success" role="status">
          {created.text} <Link to={partPath(created.part.id)}>Öppna artikelkortet</Link>
        </div>
      )}
      {error && <div className="document-error">{error}</div>}

      <button
        className="button primary"
        type="submit"
        disabled={saving || !request || numberTaken !== null || codeTaken !== null}
      >
        {saving ? "Skapar..." : "Skapa artikel"}
      </button>
    </form>
  );
}

export default NewPartForm;
