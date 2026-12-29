import { useState, type FormEvent } from "react";
import type { StockCountDetail, StockCountKind, StockCountPreview, StockLocation } from "../shared/types";
import { useApiQuery } from "../api/query";
import { workshopErrorMessage } from "../shared/messages";
import { todayIso } from "../shared/lots";
import { browserStorage, readFlag } from "../shared/storage";
import LocationSelect from "./LocationSelect";
import CountSteps from "./CountSteps";
import type { StockCountActions } from "./StockCountView";
import {
  BLIND_DEFAULT_KEY,
  COUNT_KIND_HINTS,
  COUNT_KIND_LABELS,
  DEFAULT_ROLLING_PARTS,
  MAX_ROLLING_PARTS,
  defaultCountName,
  previewText,
} from "./stockCounts";

const KINDS: StockCountKind[] = ["full", "rolling", "flagged"];

// Set under Inställningar, Lager och inventering.
const blindByDefault = () => readFlag(browserStorage(), BLIND_DEFAULT_KEY, false);

type Props = {
  kind: StockCountKind;
  locations: StockLocation[];
  actions: StockCountActions;
  onStarted: (count: StockCountDetail) => void;
  onCancel: () => void;
};

/** The first step: what to count, where, and how much it is. */
function StockCountStart({ kind: firstKind, locations, actions, onStarted, onCancel }: Props) {
  const [kind, setKind] = useState<StockCountKind>(firstKind);
  // Empty: the default name for the kind and today.
  const [name, setName] = useState("");
  const [locationId, setLocationId] = useState("");
  const [rollingParts, setRollingParts] = useState(String(DEFAULT_ROLLING_PARTS));
  const [blind, setBlind] = useState(blindByDefault);
  const [notes, setNotes] = useState("");
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  const partsWanted = Number(rollingParts);
  const partsValid =
    kind !== "rolling" || (Number.isInteger(partsWanted) && partsWanted >= 1 && partsWanted <= MAX_ROLLING_PARTS);
  const placeholderName = defaultCountName(kind, todayIso());

  const query = new URLSearchParams({ kind });
  if (locationId) query.set("location_id", locationId);
  if (kind === "rolling") query.set("parts", rollingParts);
  const preview = useApiQuery<StockCountPreview>(partsValid ? `/workshop/stock-counts/preview?${query}` : null);
  const scope = preview.data;
  const nothing = scope?.lines === 0;

  async function start(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (saving || !partsValid || nothing) return;
    setSaving(true);
    setError("");
    try {
      onStarted(
        await actions.create({
          name: name.trim() || placeholderName,
          kind,
          blind,
          location_id: locationId || null,
          parts: kind === "rolling" ? partsWanted : null,
          notes: notes.trim() || null,
        }),
      );
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte starta inventeringen."));
      setSaving(false);
    }
  }

  return (
    <form className="count-start" onSubmit={start} aria-label="Ny inventering">
      <CountSteps step={0} />
      <fieldset disabled={saving}>
        <legend>Vad ska räknas?</legend>
        <div className="count-kinds" role="radiogroup" aria-label="Typ av inventering">
          {KINDS.map((option) => (
            <label key={option} className={`count-kind ${kind === option ? "selected" : ""}`}>
              <input type="radio" name="count-kind" value={option} checked={kind === option} onChange={() => setKind(option)} />
              <span>
                <strong>{COUNT_KIND_LABELS[option]}</strong>
                <span className="part-picker-hint">{COUNT_KIND_HINTS[option]}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>

      <div className="panel-form-grid">
        <label>
          Plats
          <LocationSelect
            locations={locations}
            value={locationId}
            onChange={setLocationId}
            emptyLabel="Alla platser"
            disabled={saving}
          />
        </label>
        {kind === "rolling" && (
          <label>
            Antal artiklar
            <input
              className="panel-select"
              type="number"
              min={1}
              max={MAX_ROLLING_PARTS}
              step={1}
              value={rollingParts}
              onChange={(event) => setRollingParts(event.target.value)}
              disabled={saving}
              required
            />
          </label>
        )}
        <label>
          Namn
          <input
            className="panel-select"
            value={name}
            maxLength={100}
            placeholder={placeholderName}
            onChange={(event) => setName(event.target.value)}
            disabled={saving}
          />
        </label>
        <label>
          Kommentar (valfri)
          <input
            className="panel-select"
            value={notes}
            maxLength={2000}
            onChange={(event) => setNotes(event.target.value)}
            disabled={saving}
          />
        </label>
      </div>

      <label className="workshop-checkbox">
        <input type="checkbox" checked={blind} onChange={(event) => setBlind(event.target.checked)} disabled={saving} />
        Blindräkning: de som räknar ser inte vad systemet förväntar sig
      </label>

      <div className="count-scope" aria-live="polite">
        {!partsValid ? (
          <strong>Ange ett heltal mellan 1 och {MAX_ROLLING_PARTS}.</strong>
        ) : scope ? (
          <>
            <strong>{previewText(scope).title}</strong>
            <span>{previewText(scope).detail}</span>
          </>
        ) : preview.error !== null ? (
          <span>{workshopErrorMessage(preview.error, "Kunde inte räkna ut omfattningen. Du kan starta ändå.")}</span>
        ) : (
          <span>Räknar ut omfattningen...</span>
        )}
      </div>

      {error && <div className="document-error">{error}</div>}
      <div className="count-focus-actions">
        <button className="button primary" type="submit" disabled={saving || !partsValid || nothing}>
          {saving ? "Startar..." : "Starta och räkna"}
        </button>
        <button type="button" className="button secondary" onClick={onCancel} disabled={saving}>
          Avbryt
        </button>
      </div>
    </form>
  );
}

export default StockCountStart;
