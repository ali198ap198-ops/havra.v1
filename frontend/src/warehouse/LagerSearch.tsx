import { Suspense, lazy, useMemo, useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { MapPin, Package, ScanLine, Search } from "lucide-react";
import type { Part, StockLocation } from "../shared/types";
import { formatQuantity } from "../shared/quantities";
import { isActive, locationLabel } from "../shared/locations";
import { locationPath, partPath } from "../app/navigation";
import { buildPartSearchIndex, searchParts } from "./partSearch";
import { searchTarget } from "./overview";

const BarcodeScanner = lazy(() => import("../shared/BarcodeScanner"));

const SHOWN = 6;

type Props = { parts: Part[]; locations: StockLocation[] };

/** Finds an article or a place from anywhere on the overview: type, use a
 * hand scanner (which ends with Enter) or the camera. */
function LagerSearch({ parts, locations }: Props) {
  const navigate = useNavigate();
  const [text, setText] = useState("");
  const [scanning, setScanning] = useState(false);
  const index = useMemo(() => buildPartSearchIndex(parts), [parts]);
  const wanted = text.trim();
  const found = useMemo(() => (wanted ? searchParts(index, wanted, SHOWN) : null), [index, wanted]);
  const places = wanted
    ? locations
        .filter((item) => isActive(item) && locationLabel(item).toLowerCase().includes(wanted.toLowerCase()))
        .slice(0, 3)
    : [];

  function go(value: string) {
    const target = searchTarget(value, index, locations);
    if (target) void navigate(target);
  }

  return (
    <form
      className="wh-search"
      role="search"
      onSubmit={(event: FormEvent) => {
        event.preventDefault();
        go(text);
      }}
    >
      <div className="wh-search-row">
        <Search size={18} aria-hidden="true" />
        <input
          type="search"
          value={text}
          onChange={(event) => setText(event.target.value)}
          placeholder="Sök eller skanna artikel eller plats"
          aria-label="Sök eller skanna i lagret"
          autoComplete="off"
        />
        <button type="button" className="button secondary" onClick={() => setScanning(true)}>
          <ScanLine size={16} aria-hidden="true" /> Skanna
        </button>
      </div>
      {found && (
        <div className="wh-search-results">
          {places.map((item) => (
            <Link key={item.id} to={locationPath(item.id)}>
              <MapPin size={15} aria-hidden="true" />
              <span>{locationLabel(item)}</span>
              <span className="wh-muted">Plats</span>
            </Link>
          ))}
          {found.matches.map(({ part }) => (
            <Link key={part.id} to={partPath(part.id)}>
              <Package size={15} aria-hidden="true" />
              <span>
                <strong>{part.article_number}</strong> {part.name}
              </span>
              <span className="wh-muted">
                {formatQuantity(part.stock_quantity, part.unit)}
                {part.location ? `, ${part.location}` : ""}
              </span>
            </Link>
          ))}
          {places.length === 0 && found.matches.length === 0 && (
            <p>Ingen artikel eller plats matchar. Tryck Enter för att söka även bland batcher och gamla nummer.</p>
          )}
          {found.total > SHOWN && <button type="submit">Visa alla {found.total} träffar</button>}
        </div>
      )}
      {scanning && (
        <Suspense fallback={null}>
          <BarcodeScanner
            onCode={(code) => {
              setScanning(false);
              setText(code);
              go(code);
            }}
            onClose={() => setScanning(false)}
          />
        </Suspense>
      )}
    </form>
  );
}

export default LagerSearch;
