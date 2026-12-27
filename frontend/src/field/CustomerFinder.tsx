import { useState } from "react";
import { customersByPhone } from "../shared/phone";
import { customerFields, searchList } from "../shared/search";
import type { Customer } from "../shared/jobTypes";

type Props = {
  customers: Customer[];
  // The text to start with: the number that calls.
  initial?: string;
  busy: boolean;
  onPick: (customer: Customer) => void;
  onText?: (text: string) => void;
};

const MOST_SHOWN = 6;

// Find who calls: by the number, however it is written, or by name.
function CustomerFinder({ customers, initial = "", busy, onPick, onText }: Props) {
  const [text, setText] = useState(initial);
  const active = customers.filter((customer) => !customer.archived_at);
  const byNumber = customersByPhone(active, text);
  const hits = text.trim() ? (byNumber.length > 0 ? byNumber : searchList(active, text, customerFields)).slice(0, MOST_SHOWN) : [];
  return (
    <div className="customer-finder">
      <label className="job-field">
        <span>Telefonnummer eller namn</span>
        <input
          type="search"
          value={text}
          autoComplete="off"
          placeholder="070-123 45 67 eller Ekholm"
          onChange={(event) => {
            setText(event.target.value);
            onText?.(event.target.value);
          }}
        />
      </label>
      {text.trim() && hits.length === 0 && <p className="job-note">Ingen kund med det numret eller namnet.</p>}
      {hits.length > 0 && (
        <ul className="part-hits">
          {hits.map((customer) => (
            <li key={customer.id}>
              <button type="button" disabled={busy} onClick={() => onPick(customer)}>
                <span>
                  <strong>{customer.name}</strong>
                  <small>{customer.phone ?? "Inget telefonnummer"}</small>
                </span>
                <small>{customer.address ?? ""}</small>
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export default CustomerFinder;
