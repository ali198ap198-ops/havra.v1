import { Link } from "react-router";
import { useApiQuery } from "../api/query";
import { PATHS, setupPath } from "../app/navigation";
import { can, type UserRole } from "../shared/roles";
import { FORTNOX_STATE, type FortnoxOverview } from "./fortnox";
import { DATA_TYPES, SUPPORT_LABELS, SUPPORT_TONES, type Support } from "./systems";

function Mark({ value }: { value: Support }) {
  return <span className={`status-pill ${SUPPORT_TONES[value]}`}>{SUPPORT_LABELS[value]}</span>;
}

/** The systems and what can be moved over from each of them. */
function SystemsTab({ role }: { role: UserRole }) {
  const integrates = can(role, "manage_integrations");
  const fortnox = useApiQuery<FortnoxOverview>(integrates ? "/workshop/economy/fortnox" : null).data;
  const state = fortnox ? FORTNOX_STATE[fortnox.state] : null;
  return (
    <>
      <section className="job-card">
        <h2>Vilket system kommer ni från?</h2>
        <ul className="setup-list">
          <li>
            <span>
              <strong>Pyramid</strong>
              <small className="muted">
                Läs in Pyramids listor som fil. Kontoret kan också skicka fakturaunderlag till Pyramid och jämföra saldon.
              </small>
            </span>
            <span className="setup-list-actions">
              <Link className="button secondary" to={setupPath("file")}>
                Läs in fil
              </Link>
              {integrates && (
                <Link className="button secondary" to={PATHS.pyramid}>
                  Koppling och fält
                </Link>
              )}
            </span>
          </li>
          <li>
            <span>
              <strong>Winbas</strong>
              <small className="muted">Läs in Winbas utskrifter till Excel eller CSV. Appen känner igen rubrikerna.</small>
            </span>
            <span className="setup-list-actions">
              <Link className="button secondary" to={setupPath("file")}>
                Läs in fil
              </Link>
            </span>
          </li>
          <li>
            <span>
              <strong>Fortnox</strong> {state && <span className={`status-pill ${state.tone}`}>{state.label}</span>}
              <small className="muted">Hämta kunder och artiklar och lämna fakturautkast. Fortnox sköter fakturor och bokföring.</small>
            </span>
            <span className="setup-list-actions">
              {integrates ? (
                <Link className="button secondary" to={setupPath("fortnox")}>
                  Öppna Fortnox
                </Link>
              ) : (
                <small className="muted">Kontoret sköter den</small>
              )}
            </span>
          </li>
          <li>
            <span>
              <strong>Excel, CSV eller egen lista</strong>
              <small className="muted">Vilken lista som helst med rubriker. Mallar finns om ni börjar från noll.</small>
            </span>
            <span className="setup-list-actions">
              <Link className="button secondary" to={setupPath("file")}>
                Läs in fil
              </Link>
            </span>
          </li>
        </ul>
      </section>
      <section className="job-card">
        <h2>Det här går att flytta över</h2>
        <p className="job-note">
          Filer från Pyramid, Winbas och egna listor läses på samma sätt. Rubrikerna är hämtade ur systemens egna beskrivningar.
          Prova alltid med kontrollen först, den sparar inget.
        </p>
        <table className="table setup-support">
          <thead>
            <tr>
              <th scope="col">Uppgifter</th>
              <th scope="col">Från fil</th>
              <th scope="col">Från Fortnox</th>
            </tr>
          </thead>
          <tbody>
            {DATA_TYPES.map((type) => (
              <tr key={type.name}>
                <th scope="row">
                  {type.name}
                  {type.note && <small className="muted">{type.note}</small>}
                </th>
                <td>
                  <Mark value={type.file} />
                </td>
                <td>
                  <Mark value={type.fortnox} />
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>
    </>
  );
}

export default SystemsTab;
