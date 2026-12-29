import { useEffect, useRef, useState } from "react";
import { useNavigate, useSearchParams } from "react-router";
import { useApiClient, useApiQuery } from "../api/query";
import { setupPath } from "../app/navigation";
import { formatMoney } from "../shared/jobLogic";
import { workshopErrorMessage } from "../shared/messages";
import { can, type UserRole } from "../shared/roles";
import { formatDateTime, personName } from "../shared/utils";
import {
  FORTNOX_STATE,
  INVOICE_STATES,
  OWNERS,
  OWNER_ROWS,
  errorText,
  eventText,
  type FortnoxOverview,
  type SendResult,
} from "./fortnox";
import { resultSummary, type SetupResult } from "./setupImport";

const BASE = "/workshop/economy/fortnox";

type Fetched = { entity: "customers" | "parts"; result: SetupResult };

/** Connecting to Fortnox, and what goes between it and the app. It says
 * "Ansluten" only after Fortnox has answered with the company's name. */
function FortnoxTab({ role }: { role: UserRole }) {
  const { request } = useApiClient();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const query = useApiQuery<FortnoxOverview>(BASE);
  const [chosen, setChosen] = useState<string[]>([]);
  const [sent, setSent] = useState<SendResult[]>([]);
  const [fetched, setFetched] = useState<Fetched | null>(null);
  const [numbers, setNumbers] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const code = params.get("code");
  const state = params.get("state");
  const refused = params.get("error");
  // The code is for one use: sent once, also when React runs effects twice.
  const finishing = useRef(false);

  async function act(what: () => Promise<void>, failed: string) {
    setBusy(true);
    setError("");
    try {
      await what();
    } catch (err) {
      setError(workshopErrorMessage(err, failed));
    } finally {
      setBusy(false);
    }
  }

  const post = (path: string, body: unknown = {}) => request(`${BASE}/${path}`, { method: "POST", body: JSON.stringify(body), queue: false });

  useEffect(() => {
    if (!code || !state || finishing.current) return;
    finishing.current = true;
    void act(async () => {
      try {
        await post("finish", { code, state });
      } finally {
        navigate(setupPath("fortnox"), { replace: true });
      }
    }, "Anslutningen kunde inte slutföras.");
    // Runs for the code in the address only.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [code, state]);

  const page = query.data;
  if (!page) {
    return <p className="muted">{query.error ? workshopErrorMessage(query.error, "Kunde inte hämta Fortnox.") : "Hämtar..."}</p>;
  }
  const owner = can(role, "manage_company");
  const connected = page.state === "connected";

  async function connect() {
    const { url } = (await post("connect")) as { url: string };
    window.location.assign(url);
  }

  async function take(entity: Fetched["entity"], save: boolean) {
    const result = (await post(`fetch/${entity}`, { save })) as SetupResult;
    setFetched({ entity, result });
  }

  return (
    <>
      <section className="job-card">
        <h2>
          Fortnox <span className={`status-pill ${FORTNOX_STATE[page.state].tone}`}>{FORTNOX_STATE[page.state].label}</span>
        </h2>
        {page.state === "not_configured" && (
          <p>
            Kopplingen är byggd men inte påslagen. Den behöver ett utvecklarkonto hos Fortnox, och har inte provats mot Fortnox än. Er
            lista från Fortnox går att läsa in som fil så länge.
          </p>
        )}
        {page.state === "not_connected" && (
          <p>
            Företagets systemadministratör i Fortnox godkänner anslutningen. Appen får läsa kunder och artiklar och skapa
            fakturautkast.
          </p>
        )}
        {connected && (
          <p>
            Ansluten till <strong>{page.company_name}</strong> sedan {formatDateTime(page.verified_at)}.
          </p>
        )}
        {(error || refused || (page.last_error && !connected)) && (
          <p className="job-error-text" role="alert">
            {error || (refused ? "Anslutningen godkändes inte i Fortnox." : errorText(page.last_error))}
          </p>
        )}
        <div className="job-actions">
          {page.state === "not_connected" && owner && (
            <button type="button" className="button primary" disabled={busy} onClick={() => void act(connect, "Kunde inte börja ansluta.")}>
              Anslut till Fortnox
            </button>
          )}
          {page.state === "not_connected" && !owner && <span className="muted">Verkmästaren eller administratören ansluter.</span>}
          {connected && owner && (
            <button
              type="button"
              className="button secondary"
              disabled={busy}
              onClick={() => void act(async () => void (await request(BASE, { method: "DELETE", queue: false })), "Kunde inte koppla från.")}
            >
              Koppla från
            </button>
          )}
        </div>
        <details className="setup-owners">
          <summary>Vilket system bestämmer över vad?</summary>
          <dl>
            {OWNER_ROWS.map(({ key, label }) => (
              <div key={key}>
                <dt>{label}</dt>
                <dd>{OWNERS[page.ownership[key] ?? "havra"]}</dd>
              </div>
            ))}
          </dl>
          <p className="job-note">Saldot finns bara i Havra. Det hämtas aldrig från Fortnox och skickas aldrig dit, så inget bokas dubbelt.</p>
        </details>
      </section>

      {connected && (
        <section className="job-card">
          <h2>Hämta kunder och artiklar</h2>
          <p className="job-note">Du ser först vad som ändras. Det du sparar hamnar i Historik och går att ångra.</p>
          <div className="job-actions">
            {(["customers", "parts"] as const).map((entity) => (
              <button key={entity} type="button" disabled={busy} onClick={() => void act(() => take(entity, false), "Kunde inte hämta från Fortnox.")}>
                {entity === "customers" ? "Kontrollera kunder" : "Kontrollera artiklar"}
              </button>
            ))}
          </div>
          {fetched && (
            <div className="setup-undo" role="status">
              <p>
                {fetched.result.rows === 0
                  ? "Fortnox har inget att hämta."
                  : `${fetched.result.saved ? "Sparat. " : ""}${resultSummary(fetched.result)}`}
              </p>
              {fetched.result.errors > 0 && <p>{fetched.result.errors} rader kan inte läsas in, så inget sparas. Rätta dem i Fortnox.</p>}
              {!fetched.result.saved && fetched.result.errors === 0 && fetched.result.created + fetched.result.updated > 0 && (
                <button type="button" className="button primary" disabled={busy} onClick={() => void act(() => take(fetched.entity, true), "Kunde inte spara.")}>
                  Spara i Havra
                </button>
              )}
            </div>
          )}
        </section>
      )}

      {connected && (
        <section className="job-card">
          <h2>Lämna fakturaunderlag</h2>
          <p className="job-note">
            Fakturerade arbetsordrar blir utkast i Fortnox. Inget bokförs och inget skickas till kunden förrän någon gör det där.
            Kreditfakturor görs i Fortnox.
          </p>
          {page.waiting.length === 0 ? (
            <p className="muted">Inget väntar.</p>
          ) : (
            <ul className="setup-list">
              {page.waiting.map((order) => (
                <li key={order.work_order_id}>
                  <label className="setup-pick">
                    <input
                      type="checkbox"
                      disabled={busy || order.problem !== null}
                      checked={chosen.includes(order.work_order_id)}
                      onChange={(event) =>
                        setChosen(event.target.checked ? [...chosen, order.work_order_id] : chosen.filter((id) => id !== order.work_order_id))
                      }
                    />
                    <span>
                      <strong>Order {order.order_number}</strong> {order.customer_name}
                      {order.problem && <small className="job-error-text">{errorText(order.problem)}</small>}
                    </span>
                  </label>
                  <span>{formatMoney(order.total_amount)}</span>
                </li>
              ))}
            </ul>
          )}
          {chosen.length > 0 && (
            <button
              type="button"
              className="button primary"
              disabled={busy || chosen.length > 25}
              onClick={() =>
                void act(async () => {
                  setSent((await post("invoices", { work_order_ids: chosen })) as SendResult[]);
                  setChosen([]);
                }, "Kunde inte skicka till Fortnox.")
              }
            >
              {chosen.length > 25 ? "Högst 25 åt gången" : `Skapa ${chosen.length} utkast i Fortnox`}
            </button>
          )}
          {sent.map((result) => (
            <p key={result.order_number} className={result.error ? "job-error-text" : "job-note"} role="status">
              Order {result.order_number}: {result.error ? errorText(result.error, result.detail) : `utkast ${result.number} i Fortnox.`}
            </p>
          ))}
        </section>
      )}

      {page.invoices.length > 0 && (
        <section className="job-card">
          <h2>Lämnade underlag</h2>
          <ul className="setup-list">
            {page.invoices.map((invoice) => (
              <li key={invoice.id}>
                <span>
                  <strong>Order {invoice.order_number}</strong>
                  {invoice.number && ` · faktura ${invoice.number}`}
                  <small className="muted">{formatDateTime(invoice.created_at)}</small>
                </span>
                <span className="setup-list-actions">
                  <span className={`status-pill ${INVOICE_STATES[invoice.state].tone}`}>{INVOICE_STATES[invoice.state].label}</span>
                  {invoice.state === "uncertain" && (
                    <>
                      <input
                        aria-label={`Fakturanummer i Fortnox för order ${invoice.order_number}`}
                        inputMode="numeric"
                        placeholder="Nummer i Fortnox"
                        value={numbers[invoice.id] ?? ""}
                        onChange={(event) => setNumbers({ ...numbers, [invoice.id]: event.target.value })}
                      />
                      <button
                        type="button"
                        disabled={busy || !/^\d+$/.test(numbers[invoice.id] ?? "")}
                        onClick={() => void act(async () => void (await post(`invoices/${invoice.id}/settle`, { number: numbers[invoice.id] })), "Kunde inte spara.")}
                      >
                        Den finns
                      </button>
                      <button
                        type="button"
                        className="button secondary"
                        disabled={busy}
                        onClick={() => void act(async () => void (await post(`invoices/${invoice.id}/settle`, { number: null })), "Kunde inte spara.")}
                      >
                        Den finns inte
                      </button>
                    </>
                  )}
                </span>
              </li>
            ))}
          </ul>
          {connected && (
            <button type="button" className="button secondary" disabled={busy} onClick={() => void act(async () => void (await post("invoices/refresh")), "Kunde inte hämta status.")}>
              Uppdatera status
            </button>
          )}
        </section>
      )}

      {page.events.length > 0 && (
        <section className="job-card">
          <details>
            <summary>Händelser</summary>
            <ul className="setup-changes">
              {page.events.map((event, index) => (
                <li key={index}>
                  {eventText(event)}
                  <small className="muted">
                    {formatDateTime(event.created_at)}
                    {event.created_by && ` · ${personName(event.created_by)}`}
                  </small>
                </li>
              ))}
            </ul>
          </details>
        </section>
      )}
    </>
  );
}

export default FortnoxTab;
