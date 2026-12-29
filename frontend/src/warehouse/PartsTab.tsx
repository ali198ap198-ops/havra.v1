import { useMemo, useState } from "react";
import { ArrowDown, ArrowUp, ChevronsUpDown } from "lucide-react";
import LotSearchResults from "./LotSearchResults";
import LotTracePanel from "./LotTracePanel";
import { Link, useSearchParams } from "react-router";
import { PATHS, partPath } from "../app/navigation";
import type { Part, PartAvailability, PartCreate, StockLocation, StockLot, WorkshopUser } from "../shared/types";
import { buildPartSearchIndex, searchParts } from "./partSearch";
import LabelsButton from "./LabelsButton";
import { formatDateTime } from "../shared/utils";
import { type PartNumberActions } from "./PartNumbersPanel";
import PartCardPanel, { type PartCardActions } from "./PartCardPanel";
import NewPartForm from "./NewPartForm";
import StockTerms from "./StockTerms";
import { formatNumber, formatQuantity } from "../shared/quantities";
import { formatMoney } from "../shared/jobLogic";
import type { LoadMovements } from "./StockHistory";
import { TRACKING_LABELS, todayIso, trackingOf } from "../shared/lots";
import { useApiQuery } from "../api/query";
import { available } from "./availability";
import {
  PART_FILTERS,
  comparePartsBy,
  inFilter,
  nextSort,
  partCardTab,
  partFilter,
  partStates,
  type PartFilter,
  type Sort,
  type SortKey,
} from "./partList";
import DataTable from "../shared/DataTable";

// Rendering tens of thousands of table rows would be slow; only the first
// matches are shown and the user is asked to narrow the search.
const MAX_ROWS = 200;

const COLUMNS: { key: SortKey; label: string; number?: true }[] = [
  { key: "number", label: "Artikel" },
  { key: "location", label: "Plats" },
  { key: "stock", label: "I lager", number: true },
  { key: "reserved", label: "Reserverat", number: true },
  { key: "available", label: "Tillgängligt", number: true },
  { key: "on_order", label: "Beställt", number: true },
];

type PartsTabProps = {
  parts: Part[];
  partsById: Map<string, Part>;
  locations: StockLocation[];
  locationsById: Map<string, StockLocation>;
  loadMovements: LoadMovements;
  currentUser: WorkshopUser;
  canManage: boolean;
  onCreate: (data: PartCreate) => Promise<Part>;
  numberActions: PartNumberActions;
  cardActions: PartCardActions;
};

/** The articles: a list to search, filter and sort, and the article opened
 * from it (?artikel=<id>), which takes the list's place. */
function PartsTab({
  parts,
  partsById,
  locations,
  locationsById,
  loadMovements,
  currentUser,
  canManage,
  onCreate,
  numberActions,
  cardActions,
}: PartsTabProps) {
  // The address says what is open: ?artikel=<id> an article (&flik= one of
  // its tabs), ?visa= a filter, ?sok= a search, ?ny=1 a new article.
  const [params, setParams] = useSearchParams();
  const spokenFor = useApiQuery<PartAvailability[]>("/workshop/stock-availability").data;
  const availability = useMemo(() => new Map((spokenFor ?? []).map((each) => [each.part_id, each])), [spokenFor]);
  const linkedQuery = params.get("sok") ?? "";
  const [query, setQuery] = useState(linkedQuery);
  const [filter, setFilter] = useState<PartFilter>(partFilter(params.get("visa")));
  const [creating, setCreating] = useState(() => params.has("ny"));
  const [sort, setSort] = useState<Sort | null>(null);
  const [seenLink, setSeenLink] = useState(params);
  if (params !== seenLink) {
    setSeenLink(params);
    if (linkedQuery) setQuery(linkedQuery);
    if (params.has("visa")) setFilter(partFilter(params.get("visa")));
    if (params.has("ny")) setCreating(true);
  }
  // A batch or serial number found by the search, being traced.
  const [tracing, setTracing] = useState<StockLot | null>(null);
  const today = todayIso();

  // Keys are prepared once per list; typing in the search does not
  // re-normalize all parts.
  const chosen = useMemo(
    () => (filter === "alla" ? parts : parts.filter((part) => inFilter(part, filter, availability, today))),
    [parts, filter, availability, today],
  );
  const index = useMemo(() => buildPartSearchIndex(chosen), [chosen]);
  const { needle, matches, total, historical, historicalTotal } = useMemo(() => {
    // Sorted, the first rows are the first of all matches.
    const found = searchParts(index, query, sort ? Number.MAX_SAFE_INTEGER : MAX_ROWS);
    if (!sort) return found;
    const compare = comparePartsBy(sort, availability);
    return { ...found, matches: [...found.matches].sort((a, b) => compare(a.part, b.part)).slice(0, MAX_ROWS) };
  }, [index, query, sort, availability]);
  const counts = useMemo(
    () =>
      new Map(
        (Object.keys(PART_FILTERS) as PartFilter[]).map((key) => [
          key,
          parts.filter((part) => inFilter(part, key, availability, today)).length,
        ]),
      ),
    [parts, availability, today],
  );

  const openPart = partsById.get(params.get("artikel") ?? "");
  const showsPrice = parts.some((part) => part.unit_price !== null);
  const columns = showsPrice ? [...COLUMNS, { key: "price" as const, label: "Pris", number: true as const }] : COLUMNS;

  return (
    <>
      {openPart && (
        <PartCardPanel
          key={openPart.id}
          part={openPart}
          initialTab={partCardTab(params.get("flik"))}
          partsById={partsById}
          locations={locations}
          locationsById={locationsById}
          loadMovements={loadMovements}
          currentUser={currentUser}
          canManage={canManage}
          actions={cardActions}
          numberActions={numberActions}
          availability={availability.get(openPart.id)}
          onClose={() => setParams({})}
        />
      )}

      {/* Kept while an article is open, so the search and a half-written
          new article are there on the way back. */}
      <div className="parts-page" hidden={openPart !== undefined}>
        {canManage && creating && (
          <NewPartForm
            parts={parts}
            locations={locations}
            onCreate={onCreate}
            onAddBarcode={cardActions.addBarcode}
            onClose={() => setCreating(false)}
          />
        )}

        <div className="parts-tools">
          <input
            type="search"
            className="panel-select parts-search"
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Sök nummer, namn, streckkod eller batch"
            aria-label="Sök artiklar"
          />
          {canManage && !creating && (
            <button type="button" className="button primary" onClick={() => setCreating(true)}>
              Ny artikel
            </button>
          )}
          {canManage && (
            <Link className="button secondary" to={`${PATHS.setup}?lista=parts`}>
              Importera från fil
            </Link>
          )}
          {matches.length > 0 && (
            <LabelsButton kind="parts" ids={matches.map((match) => match.part.id)}>
              Etiketter ({matches.length})
            </LabelsButton>
          )}
        </div>

        <div className="count-chips" role="group" aria-label="Visa">
          {(Object.keys(PART_FILTERS) as PartFilter[]).map((key) => (
            <button
              key={key}
              type="button"
              className={`count-chip ${filter === key ? "selected" : ""}`}
              aria-pressed={filter === key}
              onClick={() => setFilter(key)}
            >
              {PART_FILTERS[key]} <span>{counts.get(key)}</span>
            </button>
          ))}
        </div>

        <LotSearchResults query={query} onTrace={setTracing} />
        {tracing && (
          <LotTracePanel
            key={tracing.id}
            lotId={tracing.id}
            unit={partsById.get(tracing.part_id)?.unit ?? "st"}
            currentUser={currentUser}
            onClose={() => setTracing(null)}
          />
        )}

        {historical.length > 0 && (
          <div className="part-picker-historical" role="note">
            <p className="part-picker-historical-heading">Gamla nummer som matchar sökningen</p>
            {historical.map((match) => (
              <div key={match.part.id} className="part-picker-historical-item">
                <span>
                  <s>{match.number}</s> slutade gälla {formatDateTime(match.retiredAt)}. Nuvarande nummer:{" "}
                  <strong>{match.part.article_number}</strong> {match.part.name}
                </span>
                <Link to={`${partPath(match.part.id)}&flik=nummer`}>Visa historik</Link>
              </div>
            ))}
            {historicalTotal > historical.length && (
              <p className="part-picker-hint">
                Visar {historical.length} av {historicalTotal} gamla nummer.
              </p>
            )}
          </div>
        )}

        {parts.length === 0 ? (
          <div className="count-empty">
            <strong>Inga artiklar än</strong>
            <p>
              {canManage
                ? "Läs in hela listan från en fil, eller lägg upp artiklarna en i taget."
                : "När lagret har lagt upp artiklar visas de här."}
            </p>
          </div>
        ) : matches.length === 0 ? (
          historical.length === 0 && (
            <div className="count-empty">
              <strong>Ingen artikel matchar</strong>
              <p>
                {needle ? `Sökningen "${query.trim()}"` : "Filtret"}
                {needle && filter !== "alla" ? ` och filtret ${PART_FILTERS[filter]}` : ""} ger inga träffar.
              </p>
              <button
                type="button"
                className="button secondary"
                onClick={() => {
                  setQuery("");
                  setFilter("alla");
                }}
              >
                Visa alla artiklar
              </button>
            </div>
          )
        ) : (
          <div className="data-table-wrap">
            <DataTable className="data-table parts-table">
              <thead>
                <tr>
                  {columns.map((column) => {
                    const sorted = sort?.key === column.key ? sort : null;
                    const Icon = sorted ? (sorted.descending ? ArrowDown : ArrowUp) : ChevronsUpDown;
                    return (
                      <th
                        key={column.key}
                        className={column.number ? "num" : ""}
                        aria-sort={sorted ? (sorted.descending ? "descending" : "ascending") : undefined}
                      >
                        <button type="button" onClick={() => setSort(nextSort(sort, column.key))}>
                          {column.label} <Icon size={13} aria-hidden="true" />
                        </button>
                      </th>
                    );
                  })}
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {matches.map(({ part, via, alias }) => {
                  const spoken = availability.get(part.id);
                  const free = available(part, spoken);
                  const elsewhere = part.stock_balances.filter((balance) => balance.location_code !== part.location);
                  const quiet = (quantity: number) => (quantity === 0 ? "num quiet" : "num");
                  return (
                    <tr key={part.id}>
                      <td className="parts-name">
                        <Link to={partPath(part.id)}>
                          <strong>{part.article_number}</strong> {part.name}
                        </Link>
                        {part.description && <small className="part-row-description">{part.description}</small>}
                        {(via === "alias" || via === "barcode" || via === "supplier") && (
                          <small className="part-row-description">
                            Träff på {via === "alias" ? "alias" : via === "supplier" ? "leverantörens nummer" : "streckkod"} {alias}
                          </small>
                        )}
                        {via !== "alias" && (part.aliases ?? []).length > 0 && (
                          <small className="part-row-description">Alias: {(part.aliases ?? []).join(", ")}</small>
                        )}
                      </td>
                      <td>
                        {part.location ?? "–"}
                        {elsewhere.length > 0 && (
                          <small className="part-row-description">
                            Även {elsewhere.map((balance) => balance.location_code).join(", ")}
                          </small>
                        )}
                      </td>
                      <td className="num">
                        <strong>{formatQuantity(part.stock_quantity, part.unit)}</strong>
                      </td>
                      <td className={quiet(spoken?.reserved ?? 0)}>{spokenFor ? formatNumber(spoken?.reserved ?? 0) : "–"}</td>
                      <td className="num">{spokenFor ? formatQuantity(free, part.unit) : "–"}</td>
                      <td className={quiet(spoken?.on_order ?? 0)}>{spokenFor ? formatNumber(spoken?.on_order ?? 0) : "–"}</td>
                      {showsPrice && (
                        <td className="num price">
                          {part.unit_price === null ? "–" : `${formatMoney(part.unit_price)}/${part.unit}`}
                        </td>
                      )}
                      <td>
                        {partStates(part, spoken, today).map((state) => (
                          <span key={state.text} className={`part-number-badge ${state.tone}`}>
                            {state.text}
                          </span>
                        ))}
                        {trackingOf(part) !== "none" && (
                          <span className="part-number-badge">{TRACKING_LABELS[trackingOf(part)]}</span>
                        )}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </DataTable>
          </div>
        )}
        <div className="parts-foot">
          <span className="wh-muted">
            {needle || filter !== "alla" ? `${total} av ${parts.length} artiklar.` : `${parts.length} artiklar.`}
            {total > matches.length && ` Visar de första ${matches.length}. Sök eller filtrera för att se fler.`}
          </span>
          <StockTerms />
        </div>
      </div>
    </>
  );
}

export default PartsTab;
