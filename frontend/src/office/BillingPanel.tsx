import { useState, type FormEvent } from "react";
import { Check, Copy, FileText, Pencil, Undo2 } from "lucide-react";
import type { ApiRequest, WorkshopUser } from "../shared/types";
import { byUserLabel, formatDateTime, type UserDirectory } from "../shared/utils";
import { statusText } from "../shared/statusText";
import DownloadButton from "../shared/DownloadButton";
import PriceHistory from "./PriceHistory";
import { formatQuantity } from "../shared/quantities";
import { CHARGE_UNITS, formatClock, formatMoney, waitsFor } from "../shared/jobLogic";
import { correctedSessions } from "../shared/sessionTimes";
import {
  RATE_SOURCE_TEXT,
  basisGroups,
  basisText,
  billingParty,
  chargeChange,
  decimalInput,
  discountText,
  discountTitle,
  formatPercent,
  laborChange,
  moneyInput,
  partPriceChange,
  rowDiscountText,
  workDoneText,
  type Change,
} from "./billingLogic";
import type { BillingWarning, ChargeKind, InvoiceBasis, InvoiceBasisLine, InvoiceVersion, JobDetail } from "../shared/jobTypes";

type Act = (run: () => Promise<unknown>, fallback: string, success?: string) => Promise<boolean>;

type Props = {
  apiRequest: ApiRequest;
  detail: JobDetail;
  basis: InvoiceBasis;
  busy: boolean;
  // Manages work orders: adjusts the basis of a completed job, reopens it.
  isOffice: boolean;
  canInvoice: boolean;
  currentUser: WorkshopUser;
  directory: UserDirectory;
  // Shown here, those that must be confirmed where the order is approved
  // (JobReview).
  warnings: BillingWarning[];
  // Runs a change, reloads the job and shows the outcome.
  act: Act;
  onCopied: (copied: boolean) => void;
};

const lineKey = (line: InvoiceBasisLine) => `${line.kind}:${line.ref_id ?? ""}`;

// The invoice basis of a completed job: the office's billing queue. Every
// row can be adjusted before the job is invoiced (hours, the rate, travel,
// the price of a part); the backend logs each change. Once invoiced the
// basis is frozen and shown as it was invoiced.
function BillingPanel({ apiRequest, detail, basis, busy, isOffice, canInvoice, currentUser, directory, warnings, act, onCopied }: Props) {
  const [editing, setEditing] = useState<string | null>(null);
  // The question before the order is marked as invoiced.
  const [asking, setAsking] = useState(false);
  const job = detail.work_order;
  const customer = detail.customer;
  const machine = detail.machine;
  const jobPath = `/workshop/work-orders/${job.id}`;
  const mayAdjust = isOffice && job.status === "completed";
  const discount = Number(basis.parts_discount_percent);
  const party = billingParty(basis, customer, machine, job.work_text);
  const facts = detail.invoice_facts;
  const done = facts ? workDoneText(facts) : null;
  // A corrected time is no longer what the clock said.
  const corrected = correctedSessions(detail.sessions).length > 0;
  const workedLabel = corrected ? "Arbetad tid" : "Klockan visade";

  async function save(path: string, method: "PATCH" | "PUT", change: Change, fallback: string, success: string) {
    if ("problem" in change || change.body === null) return;
    const body = change.body;
    if (await act(() => apiRequest(path, { method, body: JSON.stringify(body) }), fallback, success)) setEditing(null);
  }

  function editor(line: InvoiceBasisLine) {
    const cancel = () => setEditing(null);
    if (line.kind === "labor") {
      return (
        <LineEditor
          fields={[
            { label: "Debiterade timmar", value: decimalInput(job.billed_hours ?? line.quantity), suffix: "h" },
            {
              label: "Timpris för ordern",
              value: basis.rate_source === "order" ? moneyInput(job.hourly_rate) : "",
              placeholder: customer?.hourly_rate ? "Tomt: kundens timpris" : "Tomt: företagets timpris",
              suffix: "kr/h",
            },
          ]}
          hint={`${workedLabel} ${formatClock(job.worked_seconds)}.`}
          busy={busy}
          change={([hours = "", rate = ""]) => laborChange(job, hours, rate)}
          onSave={(change) => save(jobPath, "PATCH", change, "Kunde inte ändra arbetet.", "Arbetet är ändrat. Ändringen är loggad.")}
          onCancel={cancel}
        />
      );
    }
    if (line.kind === "part") {
      const part = detail.lines.find((item) => item.part_id === line.ref_id);
      if (!part) return null;
      return (
        <LineEditor
          fields={[
            {
              label: `Pris per ${part.unit} på ordern`,
              value: part.price_adjusted ? moneyInput(part.unit_price) : "",
              placeholder: `Tomt: listpris ${moneyInput(part.list_price ?? part.unit_price)} kr`,
              suffix: "kr",
            },
          ]}
          hint={discount > 0 ? `Rabatten ${formatPercent(discount)} dras av från priset.` : undefined}
          busy={busy}
          change={([price = ""]) => partPriceChange(part, price)}
          onSave={(change) =>
            save(`${jobPath}/parts/${part.part_id}/price`, "PUT", change, "Kunde inte ändra priset.", "Priset är ändrat. Ändringen är loggad.")
          }
          onCancel={cancel}
        />
      );
    }
    const charge = detail.charges.find((item) => item.id === line.ref_id);
    if (!charge) return null;
    const unit = CHARGE_UNITS[charge.kind as ChargeKind];
    return (
      <LineEditor
        fields={[
          { label: "Antal", value: decimalInput(charge.quantity), suffix: unit },
          {
            label: `Pris per ${unit}`,
            value: charge.price_adjusted ? moneyInput(charge.unit_price) : "",
            placeholder: charge.price_adjusted || charge.unit_price === null ? "Tomt: företagets pris" : `Tomt: ${moneyInput(charge.unit_price)} kr`,
            suffix: "kr",
          },
        ]}
        busy={busy}
        change={([quantity = "", price = ""]) => chargeChange(charge, quantity, price)}
        onSave={(change) =>
          save(`${jobPath}/charges/${charge.id}`, "PATCH", change, "Kunde inte ändra raden.", "Raden är ändrad. Ändringen är loggad.")
        }
        onCancel={cancel}
      />
    );
  }

  function copy() {
    const text = basisText({ orderNumber: job.order_number, ...party, basis, facts: detail.invoice_facts });
    if (!navigator.clipboard) {
      onCopied(false);
      return;
    }
    navigator.clipboard.writeText(text).then(
      () => onCopied(true),
      () => onCopied(false),
    );
  }

  const unpriced = basis.unpriced;
  const waits = job.status === "completed" ? waitsFor(job) : null;
  return (
    <section className="job-card billing">
      <div className="job-row spread">
        <h2>{basis.frozen ? "Fakturerad" : "Underlag för faktura"}</h2>
        <span className="job-muted">Priser exkl. moms</span>
      </div>
      <p className="job-note">
        Timpris {formatMoney(basis.hourly_rate)} ({RATE_SOURCE_TEXT[basis.rate_source]})
        {discountText(basis) ? ` · ${discountText(basis)}` : ""}
        {detail.campaign ? ` (${detail.campaign.name})` : ""}
      </p>
      {basis.frozen && party.customer && party.customer.name !== customer?.name && (
        <p className="job-note">Fakturerad till {party.customer.name}</p>
      )}
      {party.customer?.terms && <p className="job-note">Villkor: {party.customer.terms}</p>}
      {isOffice && facts && (facts.customer_number || facts.customer_reference || done) && (
        <p className="job-note">
          {[
            facts.customer_number && `Kundnr ${facts.customer_number}`,
            facts.customer_reference && `Er referens: ${facts.customer_reference}`,
            done && `Utfört ${done}`,
          ]
            .filter(Boolean)
            .join(" · ")}
        </p>
      )}

      {basisGroups(basis.lines).map((group) => (
        <section key={group.category} className={`basis-group ${group.category}`} aria-label={group.title}>
          {group.category !== "labor" && (
            <div className="basis-group-head">
              <h3>{group.title}</h3>
              <span>{formatMoney(group.subtotal)}</span>
            </div>
          )}
          <ul className="basis-lines">
            {group.lines.map((line) => {
              const key = lineKey(line);
              return (
                <li key={key}>
                  <div className="basis-line">
                    <div className="line-name">
                      <strong>
                        {line.description}
                        {line.price_adjusted && <span className="adjusted-tag">Pris ändrat</span>}
                      </strong>
                      <small>
                        {line.article_number ? `${line.article_number} · ` : ""}
                        {formatQuantity(line.quantity, line.unit)}
                        {line.unit_price !== null ? ` à ${formatMoney(line.unit_price)}` : ""}
                      </small>
                      {Number(line.discount_percent) > 0 && (
                        <small className="basis-discount">
                          {[discountTitle(line, detail.campaign ?? null), rowDiscountText(line)].filter(Boolean).join(": ")}
                        </small>
                      )}
                    </div>
                    <div className="line-amount">
                      {line.amount !== null ? formatMoney(line.amount) : <span className="missing-price">Pris saknas</span>}
                    </div>
                    {mayAdjust && (
                      <button
                        type="button"
                        className="icon-button"
                        aria-label={`Ändra ${line.description}`}
                        aria-expanded={editing === key}
                        disabled={busy}
                        onClick={() => setEditing(editing === key ? null : key)}
                      >
                        <Pencil size={16} />
                      </button>
                    )}
                  </div>
                  {editing === key && editor(line)}
                </li>
              );
            })}
          </ul>
        </section>
      ))}

      <dl className="sums">
        {Number(basis.discount_amount ?? 0) !== 0 && (
          <>
            <dt>Summa till ordinarie pris</dt>
            <dd>{formatMoney(basis.gross_amount)}</dd>
            <dt>Rabatt</dt>
            <dd>{formatMoney(-Number(basis.discount_amount))}</dd>
          </>
        )}
        <dt>Summa exkl. moms</dt>
        <dd>{formatMoney(basis.net_amount)}</dd>
        <dt>Moms {formatPercent(basis.vat_percent)}</dt>
        <dd>{formatMoney(basis.vat_amount)}</dd>
        <dt className="sum-total">Att betala</dt>
        <dd className="sum-total">{formatMoney(basis.total_amount)}</dd>
      </dl>
      {unpriced > 0 && (
        <p className="job-note warn">
          {unpriced === 1 ? "En rad saknar" : `${unpriced} rader saknar`} pris och ingår inte i summan.
          {mayAdjust ? " Sätt ett pris med pennan innan ordern markeras fakturerad." : ""}
        </p>
      )}
      <p className="job-note">
        {workedLabel} {formatClock(job.worked_seconds)}
        {job.completed_at ? `, klar ${job.completed_at.slice(0, 10)}` : ""}
        {job.invoiced_at ? `, fakturerad ${job.invoiced_at.slice(0, 10)}` : ""}
        {job.invoiced_by ? ` av ${byUserLabel(job.invoiced_by, currentUser, directory)}` : ""}.
      </p>
      {isOffice && corrected && (
        <p className="job-note warn">Arbetstiden är ändrad i efterhand. Se vad klockan visade under Arbetspass.</p>
      )}
      {mayAdjust && (
        <p className="job-note">
          Ändringar i underlaget sparas i ändringsloggen.
          {job.approved_at ? " Ordern är godkänd: ändrar du något ska den godkännas igen." : ""}
        </p>
      )}
      {warnings.length > 0 && (
        <div className="job-note warn billing-check" role="status">
          <strong>Kontrollera innan ni fakturerar</strong>
          <ul>
            {warnings.map((warning) => (
              <li key={`${warning.code}:${warning.text}`}>{warning.text}</li>
            ))}
          </ul>
          <small>Bara för kontoret. Står aldrig på kundens underlag.</small>
        </div>
      )}

      {canInvoice && job.status === "completed" && !job.approved_at && (
        <p className="job-note">Ordern faktureras när den är granskad och godkänd.</p>
      )}
      {waits && <p className="job-note warn">Väntar på {waits}. Bocka av under Orderlagt och lego, sedan kan ordern faktureras.</p>}

      {isOffice && (
        <div className="job-actions">
          <button type="button" className="button secondary" onClick={copy}>
            <Copy size={18} /> Kopiera underlag
          </button>
          <DownloadButton
            className="button secondary"
            fetchFile={() => apiRequest(`${jobPath}/invoice-basis.pdf`)}
            fileName={`fakturaunderlag-${job.order_number}.pdf`}
          >
            <FileText size={18} /> Fakturaunderlag (PDF)
          </DownloadButton>
          {canInvoice && job.status === "completed" && (
            <button
              type="button"
              className="button primary"
              disabled={busy || unpriced > 0 || waits !== null || !job.approved_at || !customer}
              aria-expanded={asking}
              onClick={() => setAsking(true)}
            >
              <Check size={18} /> Markera fakturerad
            </button>
          )}
        </div>
      )}
      {asking && canInvoice && job.status === "completed" && job.approved_at && customer && (
        <div className="invoice-confirm" role="alertdialog" aria-label="Bekräfta fakturan">
          <p>
            Fakturera <strong>{formatMoney(basis.total_amount)}</strong> inkl. moms till <strong>{customer.name}</strong>?
          </p>
          <p className="job-note">Underlaget låses. Blir något fel rättar du det med Rätta fakturan, och båda sparas.</p>
          <div className="job-row wrap">
            <button
              type="button"
              className="button primary"
              disabled={busy}
              onClick={() =>
                void act(
                  () => apiRequest(`${jobPath}/invoiced`, { method: "POST" }),
                  "Kunde inte markera som fakturerad.",
                  "Markerad som fakturerad. Underlaget är låst.",
                ).then(() => setAsking(false))
              }
            >
              Ja, markera fakturerad
            </button>
            <button type="button" className="button ghost" autoFocus onClick={() => setAsking(false)}>
              Avbryt
            </button>
          </div>
        </div>
      )}
      {canInvoice && job.status === "invoiced" && (
        <CorrectInvoice
          exported={currentInvoice(detail.invoices ?? [])?.exported ?? false}
          busy={busy}
          onCorrect={(reason, alreadySent) =>
            act(
              () =>
                apiRequest(`${jobPath}/correct-invoice`, {
                  method: "POST",
                  body: JSON.stringify({ reason, already_sent: alreadySent }),
                }),
              "Kunde inte rätta fakturan.",
              alreadySent
                ? "Fakturan är krediterad. Rätta ordern, godkänn den och markera den fakturerad igen."
                : "Fakturan är makulerad. Rätta ordern, godkänn den och markera den fakturerad igen.",
            )
          }
        />
      )}
      {canInvoice && <PriceHistory jobId={job.id} currentUser={currentUser} directory={directory} />}
      {isOffice && (detail.invoices ?? []).length > 0 && (
        <InvoiceHistory
          invoices={detail.invoices ?? []}
          orderNumber={job.order_number}
          currentUser={currentUser}
          directory={directory}
          fetchPdf={(version) => apiRequest(`${jobPath}/invoice-basis.pdf?version=${version}`)}
        />
      )}
    </section>
  );
}

/** The invoice that holds: the last one that nothing took back. */
function currentInvoice(invoices: InvoiceVersion[]): InvoiceVersion | undefined {
  const takenBack = new Set(invoices.map((each) => each.corrects_id));
  return invoices.findLast((each) => each.kind === "invoice" && !takenBack.has(each.id));
}

// An invoice that was wrong: why, and whether it has left the company. The
// backend voids or credits it and opens the order; nothing is erased.
function CorrectInvoice({
  exported,
  busy,
  onCorrect,
}: {
  exported: boolean;
  busy: boolean;
  onCorrect: (reason: string, alreadySent: boolean) => Promise<boolean>;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [sent, setSent] = useState<boolean | null>(exported ? true : null);

  if (!open) {
    return (
      <div className="job-actions">
        <button type="button" className="button secondary" disabled={busy} onClick={() => setOpen(true)}>
          <Undo2 size={18} aria-hidden="true" /> Rätta fakturan
        </button>
      </div>
    );
  }
  return (
    <form
      className="basis-edit invoice-correct"
      onSubmit={(event) => {
        event.preventDefault();
        if (busy || !reason.trim() || sent === null) return;
        void onCorrect(reason.trim(), sent);
      }}
    >
      <label className="job-field">
        <span>Vad är fel på fakturan?</span>
        <textarea
          rows={2}
          maxLength={500}
          autoFocus
          value={reason}
          placeholder="T.ex. fel antal timmar, fel kund."
          onChange={(event) => setReason(event.target.value)}
        />
      </label>
      {exported ? (
        <p className="job-note">Fakturan är exporterad till ekonomisystemet. Den krediteras, och krediten exporteras på samma sätt.</p>
      ) : (
        <fieldset className="invoice-sent">
          <legend>Har fakturan skickats till kunden eller bokförts?</legend>
          <label className="job-check">
            <input type="radio" name="invoice-sent" checked={sent === true} onChange={() => setSent(true)} />
            Ja, då krediteras den
          </label>
          <label className="job-check">
            <input type="radio" name="invoice-sent" checked={sent === false} onChange={() => setSent(false)} />
            Nej, då makuleras den
          </label>
        </fieldset>
      )}
      <p className="job-note">
        Den gamla fakturan sparas i historiken. Ordern öppnas för kontoret, rättas, godkänns och faktureras på nytt.
      </p>
      <div className="job-row wrap">
        <button type="submit" className="button primary" disabled={busy || !reason.trim() || sent === null}>
          {sent === false ? "Makulera och öppna ordern" : "Kreditera och öppna ordern"}
        </button>
        <button type="button" className="button ghost" onClick={() => setOpen(false)}>
          Avbryt
        </button>
      </div>
    </form>
  );
}

// Every invoice of the order and what took it back.
function InvoiceHistory({
  invoices,
  orderNumber,
  currentUser,
  directory,
  fetchPdf,
}: {
  invoices: InvoiceVersion[];
  orderNumber: string;
  currentUser: WorkshopUser;
  directory: UserDirectory;
  fetchPdf: (version: number) => Promise<unknown>;
}) {
  const versionOf = new Map(invoices.map((each) => [each.id, each.version]));
  return (
    <details className="invoice-history" open={invoices.length > 1}>
      <summary>Fakturor på ordern ({invoices.length})</summary>
      <ul>
        {invoices.map((each) => (
          <li key={each.id}>
            <div>
              <strong>
                {statusText("invoice", each.kind)} {each.version}
                {each.corrects_id ? ` av faktura ${versionOf.get(each.corrects_id) ?? ""}` : ""}
              </strong>{" "}
              {formatMoney(each.total_amount)}
              {each.reason && <p>{each.reason}</p>}
              <small className="job-muted">
                {formatDateTime(each.created_at)} av {byUserLabel(each.created_by, currentUser, directory)}
                {each.exported ? " · exporterad" : ""}
              </small>
            </div>
            <DownloadButton
              className="button ghost"
              fetchFile={() => fetchPdf(each.version)}
              fileName={`fakturaunderlag-${orderNumber}-${each.version}.pdf`}
            >
              <FileText size={16} aria-hidden="true" /> PDF
            </DownloadButton>
          </li>
        ))}
      </ul>
    </details>
  );
}

type Field = { label: string; value: string; placeholder?: string; suffix: string };

// The inline form under a row: its fields, the problem with what is typed,
// Spara and Avbryt.
function LineEditor({
  fields,
  hint,
  busy,
  change,
  onSave,
  onCancel,
}: {
  fields: Field[];
  hint?: string;
  busy: boolean;
  change: (values: string[]) => Change;
  onSave: (change: Change) => Promise<void>;
  onCancel: () => void;
}) {
  const [values, setValues] = useState(() => fields.map((field) => field.value));
  const result = change(values);
  const problem = "problem" in result ? result.problem : "";
  const unchanged = !("problem" in result) && result.body === null;

  function submit(event: FormEvent) {
    event.preventDefault();
    if (problem || unchanged || busy) return;
    void onSave(result);
  }

  return (
    <form className="basis-edit" onSubmit={submit}>
      <div className="job-row wrap">
        {fields.map((field, index) => (
          <label key={field.label} className="job-field grow">
            <span>
              {field.label} ({field.suffix})
            </span>
            <input
              value={values[index]}
              inputMode="decimal"
              placeholder={field.placeholder}
              aria-invalid={problem !== ""}
              // The first field gets the focus when the row opens.
              autoFocus={index === 0}
              onChange={(event) => setValues(values.map((value, i) => (i === index ? event.target.value : value)))}
            />
          </label>
        ))}
      </div>
      {hint && <p className="job-note">{hint}</p>}
      {problem && <p className="job-note warn">{problem}</p>}
      <div className="job-row">
        <button type="submit" className="button primary" disabled={busy || problem !== "" || unchanged}>
          Spara
        </button>
        <button type="button" className="button ghost" onClick={onCancel}>
          Avbryt
        </button>
      </div>
    </form>
  );
}

export default BillingPanel;
