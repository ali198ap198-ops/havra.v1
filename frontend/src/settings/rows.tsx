import { useId, type ReactNode } from "react";
import { Link } from "react-router";
import { ChevronRight, ExternalLink } from "lucide-react";
import { SETTINGS_IDS, type SettingsGroup } from "../app/navigation";
import { GROUP_TITLES } from "./groups";

/** One group: its heading, a line on what it is, and its rows in a card. */
export function Group({ group, title, hint, children }: { group: SettingsGroup; title?: string; hint: string; children: ReactNode }) {
  const id = SETTINGS_IDS[group];
  return (
    <section id={id} className="settings-group" aria-labelledby={`${id}-rubrik`}>
      <h2 id={`${id}-rubrik`}>{title ?? GROUP_TITLES[group]}</h2>
      <p className="settings-hint">{hint}</p>
      <div className="settings-card">{children}</div>
    </section>
  );
}

function Text({ label, hint }: { label: string; hint?: ReactNode }) {
  return (
    <span className="settings-text">
      <span className="settings-label">{label}</span>
      {hint && <small>{hint}</small>}
    </span>
  );
}

/** A row that opens something: a page in the app, a page on the website
 * (href) or a dialog (onClick). */
export function OpenRow({ label, hint, to, href, onClick }: { label: string; hint?: ReactNode; to?: string; href?: string; onClick?: () => void }) {
  const text = <Text label={label} hint={hint} />;
  if (to)
    return (
      <Link className="settings-row" to={to}>
        {text}
        <ChevronRight size={18} aria-hidden="true" />
      </Link>
    );
  if (href)
    return (
      <a className="settings-row" href={href} target="_blank" rel="noopener noreferrer">
        {text}
        <ExternalLink size={16} aria-hidden="true" />
      </a>
    );
  return (
    <button type="button" className="settings-row" onClick={onClick}>
      {text}
      <ChevronRight size={18} aria-hidden="true" />
    </button>
  );
}

/** On or off. The whole row can be pressed. */
export function SwitchRow({ label, hint, on, onChange }: { label: string; hint?: string; on: boolean; onChange: (on: boolean) => void }) {
  const id = useId();
  return (
    <label className="settings-row" htmlFor={id}>
      <Text label={label} hint={hint} />
      <input id={id} type="checkbox" role="switch" className="switch" checked={on} onChange={(event) => onChange(event.target.checked)} />
    </label>
  );
}

/** One choice from a list. */
export function ChoiceRow({ label, hint, value, options, onChange }: { label: string; hint?: string; value: string; options: readonly { value: string; label: string }[]; onChange: (value: string) => void }) {
  const id = useId();
  return (
    <div className="settings-row">
      <label htmlFor={id} className="settings-text">
        <span className="settings-label">{label}</span>
        {hint && <small>{hint}</small>}
      </label>
      <select id={id} value={value} onChange={(event) => onChange(event.target.value)}>
        {options.map((option) => (
          <option key={option.value} value={option.value}>
            {option.label}
          </option>
        ))}
      </select>
    </div>
  );
}

/** Something to read, or a row with its own button. */
export function InfoRow({ label, hint, children }: { label: string; hint?: ReactNode; children?: ReactNode }) {
  return (
    <div className="settings-row">
      <Text label={label} hint={hint} />
      {children}
    </div>
  );
}
