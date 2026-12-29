import { Info } from "lucide-react";

const TERMS = [
  ["Fysiskt i lager", "Det som står på hyllorna och i bilarna enligt systemet."],
  ["Reserverat", "Planerat till öppna arbetsordrar men inte uttaget än."],
  ["Tillgängligt", "Fysiskt minus reserverat. Det kan du använda till något nytt."],
  ["Beställt", "På väg från leverantören. Räknas inte i saldot."],
  ["Mottaget", "Inlevererat och tillagt i saldot. Resten av beställningen ligger kvar som beställd."],
  ["Utgånget", "Batchen har passerat bäst före. Den räknas i saldot men väljs aldrig automatiskt vid uttag."],
] as const;

/** What the balances mean: the same words on every page of the warehouse. */
function StockTerms() {
  return (
    <details className="stock-terms">
      <summary>
        <Info size={15} aria-hidden="true" /> Vad betyder saldona?
      </summary>
      <dl>
        {TERMS.map(([term, meaning]) => (
          <div key={term}>
            <dt>{term}</dt>
            <dd>{meaning}</dd>
          </div>
        ))}
      </dl>
    </details>
  );
}

export default StockTerms;
