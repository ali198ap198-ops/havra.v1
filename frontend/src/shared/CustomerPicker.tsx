import { useMemo, useState } from "react";
import { customerFields, searchList } from "./search";
import type { Customer } from "./jobTypes";

type Props = {
  customers: Customer[];
  value: string;
  onChange: (customerId: string) => void;
  disabled?: boolean;
};

// Choosing the customer of a work order without a machine: type part of
// the name, number or phone and the list narrows. The number or town is
// shown too, since two customers may have the same name.
function CustomerPicker({ customers, value, onChange, disabled = false }: Props) {
  const [query, setQuery] = useState("");
  const active = useMemo(
    () => customers.filter((each) => !each.archived_at || each.id === value).sort((a, b) => a.name.localeCompare(b.name, "sv")),
    [customers, value],
  );
  const hits = useMemo(() => searchList(active, query, customerFields), [active, query]);
  const selected = active.find((each) => each.id === value);
  const choices = selected && !hits.includes(selected) ? [selected, ...hits] : hits;
  const searching = query.trim() !== "";

  function search(text: string) {
    setQuery(text);
    if (text.trim() === "") return;
    const found = searchList(active, text, customerFields);
    const [only] = found;
    if (found.length === 1 && only) onChange(only.id);
  }

  const label = (each: Customer) =>
    [each.name, each.customer_number && `Kundnr ${each.customer_number}`, each.address].filter(Boolean).join(" · ");

  return (
    <div className="machine-picker">
      <input
        type="search"
        value={query}
        disabled={disabled}
        onChange={(event) => search(event.target.value)}
        placeholder="Sök namn, nummer, telefon"
        aria-label="Sök kund att välja"
      />
      <select value={value} disabled={disabled} onChange={(event) => onChange(event.target.value)} aria-label="Kund">
        <option value="">{searching ? `Ingen kund (${hits.length} träffar)` : "Ingen kund"}</option>
        {choices.map((each) => (
          <option key={each.id} value={each.id}>
            {label(each)}
          </option>
        ))}
      </select>
      {searching && hits.length === 0 && <p className="job-note warn">Ingen kund matchar "{query.trim()}".</p>}
    </div>
  );
}

export default CustomerPicker;
