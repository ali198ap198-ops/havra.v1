import { useEffect, useEffectEvent, useRef, useState } from "react";
import { Link } from "react-router";
import type {
  CountReason,
  Part,
  PartCreate,
  StockCountCreate,
  StockCountDetail,
  StockCountEntryCreate,
  StockCountLine,
  StockCountUnknown,
  StockCountUnknownCreate,
  StockCountUnknownResolve,
  StockLocation,
  WorkshopUser,
} from "../shared/types";
import { workshopErrorMessage } from "../shared/messages";
import { byUserLabel, formatDateTime, personName } from "../shared/utils";
import { formatMoney } from "../shared/jobLogic";
import { warehousePath } from "../app/navigation";
import { useMessagePolling } from "../messages/useMessagePolling";
import { useUserDirectory } from "../shared/userDirectory";
import { locationLabel } from "../shared/locations";
import { browserStorage, readFlag, writeFlag } from "../shared/storage";
import {
  COUNT_KIND_LABELS,
  COUNT_STATUS_LABELS,
  HIDE_EXPECTED_KEY,
  approvalBlock,
  approvalConfirmation,
  hasDifference,
  pendingEntries,
  pendingFromDrafts,
  countedProgress,
  reviewSummary,
  withQueuedCounts,
  withSavedLines,
  withoutSaved,
  type CountDrafts,
} from "./stockCounts";
import { useQueuedFor, useReloadWhenDelivered } from "../offline/OfflineContext";
import { queuedCounts, queuedFound } from "../offline/projection";
import { ArrowLeft, CircleCheck, Download } from "lucide-react";
import { can } from "../shared/roles";
import CountSteps from "./CountSteps";
import OwnCountReason from "./OwnCountReason";
import DownloadButton from "../shared/DownloadButton";
import { REPORT_FORMATS, type ReportFormat } from "../shared/download";
import StockCountCounting from "./StockCountCounting";
import StockCountLines from "./StockCountLines";
import StockCountUnknowns from "./StockCountUnknowns";

// Provided by WorkshopPage; each reloads the list of counts (and the
// parts, when stock changed) after it.
export type StockCountActions = {
  load: (countId: string) => Promise<StockCountDetail>;
  create: (data: StockCountCreate) => Promise<StockCountDetail>;
  /** The saved lines; null when the entries were kept on the phone. */
  addEntries: (countId: string, entries: StockCountEntryCreate[]) => Promise<StockCountLine[] | null>;
  updateLine: (
    countId: string,
    lineId: string,
    data: { reason?: CountReason | null; note?: string | null },
  ) => Promise<StockCountLine>;
  addUnknown: (countId: string, data: StockCountUnknownCreate) => Promise<StockCountUnknown>;
  resolveUnknown: (countId: string, unknownId: string, data: StockCountUnknownResolve) => Promise<StockCountUnknown>;
  submit: (countId: string) => Promise<StockCountDetail>;
  recount: (countId: string, lineIds: string[]) => Promise<StockCountDetail>;
  /** With a reason when whoever approves has counted in it. */
  approve: (countId: string, ownCountReason?: string) => Promise<StockCountDetail>;
  cancel: (countId: string) => Promise<StockCountDetail>;
  /** A new article for unknown goods, with no stock: the count gives it. */
  createPart: ((data: PartCreate, barcode: string | null) => Promise<Part>) | null;
  // The count as a CSV or Excel file; resolves to a File.
  report: (countId: string, format: ReportFormat) => Promise<unknown>;
};

// The time alone for today: "05:05"; a day-old save shows its date.
function savedTime(value: string): string {
  const date = new Date(value);
  return date.toDateString() === new Date().toDateString()
    ? date.toLocaleTimeString("sv-SE", { hour: "2-digit", minute: "2-digit" })
    : formatDateTime(value);
}

type Props = {
  countId: string;
  parts: Part[];
  locations: StockLocation[];
  locationsById: Map<string, StockLocation>;
  currentUser: WorkshopUser;
  canCount: boolean;
  canApprove: boolean;
  actions: StockCountActions;
  onClose: () => void;
};

type Loaded = { detail: StockCountDetail | null; error: string };
type Confirming = "approve" | "cancel" | null;

/** One stock count: counting it, reviewing it, or reading it once closed. */
function StockCountView({
  countId,
  parts,
  locations,
  locationsById,
  currentUser,
  canCount,
  canApprove,
  actions,
  onClose,
}: Props) {
  const userDirectory = useUserDirectory();
  const [loaded, setLoaded] = useState<Loaded>({ detail: null, error: "" });
  const [drafts, setDrafts] = useState<CountDrafts>({});
  // The counter's own choice to count blind; kept on the device.
  const [hideExpected, setHideExpected] = useState(() => readFlag(browserStorage(), HIDE_EXPECTED_KEY, false));
  const [recountIds, setRecountIds] = useState<ReadonlySet<string>>(new Set());
  const [confirming, setConfirming] = useState<Confirming>(null);
  const [ownReason, setOwnReason] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [success, setSuccess] = useState("");
  const confirmRef = useRef<HTMLDivElement>(null);

  const load = useEffectEvent((id: string) => actions.load(id));
  // Counted on the phone while offline: shown on top of the server's count
  // until sent, then the count is fetched again.
  const queued = useQueuedFor(countId);
  useReloadWhenDelivered(countId, () => {
    actions.load(countId).then(
      (detail) => setLoaded({ detail, error: "" }),
      () => undefined,
    );
  });
  useEffect(() => {
    let cancelled = false;
    load(countId).then(
      (detail) => {
        if (!cancelled) setLoaded({ detail, error: "" });
      },
      (err) => {
        if (!cancelled) setLoaded({ detail: null, error: workshopErrorMessage(err, "Kunde inte hämta inventeringen.") });
      },
    );
    return () => {
      cancelled = true;
    };
  }, [countId]);

  // Others count at the same time: what they saved comes in while the
  // page is open. Not while something is being saved here, and dropped if
  // something was saved meanwhile, so nothing goes back a step.
  const saves = useRef(0);
  useMessagePolling(() => {
    if (busy || loaded.detail === null || (loaded.detail.status !== "counting" && loaded.detail.status !== "review")) return;
    const before = saves.current;
    actions.load(countId).then(
      (detail) => {
        if (saves.current === before) setLoaded({ detail, error: "" });
      },
      // Offline, or a passing error: the next round tries again.
      () => undefined,
    );
  });

  // The next step starts at its top: the summary, or the receipt.
  const topRef = useRef<HTMLDivElement>(null);
  const status = loaded.detail?.status;
  const shownStatus = useRef(status);
  useEffect(() => {
    if (shownStatus.current && status !== shownStatus.current) topRef.current?.scrollIntoView?.({ block: "start" });
    shownStatus.current = status;
  }, [status]);

  useEffect(() => {
    if (confirming) confirmRef.current?.focus();
  }, [confirming]);

  const count = loaded.detail ? withQueuedCounts(loaded.detail, queuedCounts(queued, countId)) : null;
  if (!count) {
    return (
      <div className="list-section workshop-detail">
        <button type="button" className="button ghost back" onClick={onClose}>
          Alla inventeringar
        </button>
        {loaded.error ? (
          <div className="document-error workshop-form-message">{loaded.error}</div>
        ) : (
          <p>Hämtar inventeringen...</p>
        )}
      </div>
    );
  }

  const open = count.status === "counting" || count.status === "review";
  const counting = count.status === "counting" && canCount;
  const unsaved = pendingEntries(count.lines, pendingFromDrafts(drafts, count.lines)).length;
  const uncounted = count.line_count - count.counted_count;
  const ownCount = count.counted_by_you && can(currentUser.role, "approve_own_counts");
  const block = approvalBlock(count, canApprove, ownCount);
  const mayCancel = open && (count.created_by === currentUser.id || canApprove) && canCount;
  const scope = count.location_id ? locationsById.get(count.location_id) : undefined;

  function setDetail(detail: StockCountDetail) {
    saves.current += 1;
    setLoaded({ detail, error: "" });
  }

  // Runs a change; afterwards shows `done`, or the error and the count as
  // it is now (someone else may have changed it).
  async function run(change: () => Promise<void>, done: string, failure: string) {
    saves.current += 1;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      await change();
      if (done) setSuccess(done);
    } catch (err) {
      setError(workshopErrorMessage(err, failure));
      try {
        setDetail(await actions.load(countId));
      } catch {
        // The error above is the one to show.
      }
    } finally {
      setBusy(false);
      setConfirming(null);
    }
  }

  async function saveEntries(entries: StockCountEntryCreate[]) {
    if (!count) return;
    saves.current += 1;
    setBusy(true);
    setError("");
    setSuccess("");
    try {
      const saved = await actions.addEntries(count.id, entries);
      if (saved === null) {
        setSuccess("Räkningen är sparad på telefonen och skickas när du har täckning.");
      } else if (loaded.detail) {
        setDetail(withSavedLines(loaded.detail, saved));
      }
      const savedIds = entries.flatMap((entry) => ("line_id" in entry ? [entry.line_id] : []));
      setDrafts((current) => withoutSaved(current, savedIds));
    } finally {
      setBusy(false);
    }
  }

  async function addUnknown(data: StockCountUnknownCreate) {
    if (!count) return;
    setBusy(true);
    try {
      const unknown = await actions.addUnknown(count.id, data);
      setDetail({
        ...count,
        unknowns: [...count.unknowns, unknown],
        open_unknown_count: count.open_unknown_count + 1,
        counted_by_you: true,
      });
    } finally {
      setBusy(false);
    }
  }

  async function resolveUnknown(unknownId: string, data: StockCountUnknownResolve) {
    if (!count) return;
    setBusy(true);
    try {
      await actions.resolveUnknown(count.id, unknownId, data);
      // A linked item is counted on a line, which may be new.
      setDetail(await actions.load(count.id));
    } finally {
      setBusy(false);
    }
  }

  async function updateLine(lineId: string, data: { reason?: CountReason | null; note?: string | null }) {
    if (!count) return;
    saves.current += 1;
    const line = await actions.updateLine(count.id, lineId, data);
    saves.current += 1;
    setLoaded((current) =>
      current.detail
        ? {
            ...current,
            detail: {
              ...current.detail,
              lines: current.detail.lines.map((item) => (item.id === line.id ? line : item)),
            },
          }
        : current,
    );
  }

  function pickForRecount(lineId: string, picked: boolean) {
    setRecountIds((current) => {
      const next = new Set(current);
      if (picked) next.add(lineId);
      else next.delete(lineId);
      return next;
    });
  }

  async function giveReason(lineIds: string[], reason: CountReason) {
    setBusy(true);
    try {
      for (const lineId of lineIds) await updateLine(lineId, { reason });
    } finally {
      setBusy(false);
    }
  }

  const progress = countedProgress(count);
  const summary = reviewSummary(count);
  const place = scope ? locationLabel(scope) : "Alla platser";
  const adjusted = count.lines.filter(hasDifference).length;
  const by = (userId: string | null) => byUserLabel(userId, currentUser, userDirectory);
  const about = [
    COUNT_KIND_LABELS[count.kind],
    place,
    count.blind ? "blindräkning" : "",
    `startad ${formatDateTime(count.created_at)} av ${by(count.created_by)}`,
    count.submitted_at ? `skickad till granskning ${formatDateTime(count.submitted_at)} av ${by(count.submitted_by)}` : "",
  ]
    .filter(Boolean)
    .join(", ");

  return (
    <div className="count-view" ref={topRef}>
      <div className="count-header">
        <button type="button" className="button ghost back" onClick={onClose} disabled={busy}>
          <ArrowLeft size={16} aria-hidden="true" /> Alla inventeringar
        </button>
        <div className="count-title">
          <h2>
            {count.name} <span className={`count-status ${count.status}`}>{COUNT_STATUS_LABELS[count.status]}</span>
          </h2>
          <CountSteps step={count.status === "counting" ? 1 : count.status === "review" ? 2 : 3} />
        </div>
        <p className="wh-muted count-about">
          {about}.{count.notes && ` ${count.notes}`}
        </p>
        {count.status === "counting" && (
          <div className="count-progress">
            <progress max={Math.max(count.line_count, 1)} value={count.counted_count} aria-label="Räknade rader" />
            <strong>{progress.text}</strong>
            {summary.lastSaved && <span className="wh-muted">Senast sparat {savedTime(summary.lastSaved)}</span>}
          </div>
        )}
      </div>

      {error && <div className="notice error">{error}</div>}
      {success && <div className="workshop-success">{success}</div>}
      {queued.some((entry) => entry.state === "pending") && (
        <p className="job-note">
          <span className="pending-tag">Väntar på täckning</span> Det du räknat utan täckning finns med i siffrorna och
          skickas automatiskt.
          {queuedFound(queued, countId) > 0 && ` ${queuedFound(queued, countId)} artiklar på oväntad plats visas när de har skickats.`}
        </p>
      )}

      {counting && (
        <StockCountCounting
          count={count}
          parts={parts}
          locations={locations}
          drafts={drafts}
          onDraftsChange={setDrafts}
          onSave={saveEntries}
          onUnknown={addUnknown}
          hideExpected={hideExpected}
          onHideExpectedChange={(hide) => {
            setHideExpected(hide);
            writeFlag(browserStorage(), HIDE_EXPECTED_KEY, hide, false);
          }}
          onReason={(lineId, reason) => updateLine(lineId, { reason })}
          busy={busy}
          userId={currentUser.id}
        />
      )}

      {!open && (
        <section className={`count-done ${count.status}`} aria-label="Kvitto">
          <h3>
            {count.status === "approved" && <CircleCheck size={20} aria-hidden="true" />}
            {count.status === "approved" ? "Inventeringen är klar" : "Inventeringen avbröts"}
          </h3>
          <p>
            {count.status === "approved"
              ? `Godkänd ${formatDateTime(count.approved_at)} av ${by(count.approved_by)}. ${
                  adjusted === 0 ? "Allt stämde, inga saldon ändrades." : `${adjusted} ${adjusted === 1 ? "saldo" : "saldon"} rättades i lagret.`
                }`
              : `Avbruten ${formatDateTime(count.cancelled_at)} av ${by(count.cancelled_by)}. Inget i lagret ändrades.`}
          </p>
          <div className="count-focus-actions">
            {REPORT_FORMATS.map(({ format, label }) => (
              <DownloadButton key={format} fetchFile={() => actions.report(count.id, format)} fileName={`inventering.${format}`}>
                <Download size={16} aria-hidden="true" /> Ladda ner rapport ({label})
              </DownloadButton>
            ))}
            {count.status === "approved" && <Link to={warehousePath("reports")}>Se ändringarna i lagerhändelserna</Link>}
          </div>
        </section>
      )}

      {count.status !== "counting" && (
        <dl className="count-summary">
          <div>
            <dt>Räknade rader</dt>
            <dd>
              {count.counted_count} av {count.line_count}
            </dd>
          </div>
          {count.shows_expected && (
            <div>
              <dt>Avvikelser</dt>
              <dd>{summary.differing}</dd>
            </div>
          )}
          {count.shows_expected && count.difference_value !== null && (
            <div>
              <dt>Värde av differenserna</dt>
              <dd>{formatMoney(count.difference_value)}</dd>
            </div>
          )}
          {open && (
            <div className={summary.needsReason > 0 ? "warning" : ""}>
              <dt>Saknar orsak</dt>
              <dd>{summary.needsReason}</dd>
            </div>
          )}
          <div className={count.open_unknown_count > 0 ? "warning" : ""}>
            <dt>Okända varor</dt>
            <dd>{count.open_unknown_count > 0 ? `${count.open_unknown_count} att hantera` : count.unknowns.length}</dd>
          </div>
          <div>
            <dt>Räknat av</dt>
            <dd className="text">{summary.counters.map(personName).join(", ") || "Ingen"}</dd>
          </div>
        </dl>
      )}

      <StockCountUnknowns
        unknowns={count.unknowns}
        parts={parts}
        currentUser={currentUser}
        canResolve={open && canCount}
        hideStock={!count.shows_expected}
        busy={busy}
        onResolve={resolveUnknown}
        onCreatePart={actions.createPart}
      />

      <StockCountLines
        key={count.status}
        folded={counting}
        onReasons={giveReason}
        count={count}
        hideExpected={counting && hideExpected}
        canEdit={open && canCount}
        selectable={count.status === "review" && canApprove}
        selected={recountIds}
        onSelect={pickForRecount}
        onUpdate={updateLine}
        busy={busy}
      />

      {open && (canCount || canApprove) && (
        <div className={`count-actions${counting && uncounted > 0 ? " waiting" : ""}`}>
          {counting && (
            <>
              <button
                type="button"
                className="button primary"
                onClick={() =>
                  void run(
                    async () => setDetail(await actions.submit(count.id)),
                    "Inventeringen är skickad till granskning.",
                    "Kunde inte skicka inventeringen.",
                  )
                }
                disabled={busy || unsaved > 0 || uncounted > 0}
              >
                Skicka till granskning
              </button>
              <p className="part-picker-hint">
                {unsaved > 0
                  ? "Spara det du har skrivit först."
                  : uncounted > 0
                    ? `${uncounted === 1 ? "1 rad är kvar" : `${uncounted} rader är kvar`} att räkna. Finns inget på hyllan väljer du Tom hylla.`
                    : "Allt är räknat. En administratör eller verkmästare granskar och godkänner."}
              </p>
            </>
          )}

          {count.status === "review" && !canApprove && <p className="part-picker-hint">{block}</p>}
          {count.status === "review" && canApprove && (
            <>
              <button
                type="button"
                className="button secondary"
                onClick={() =>
                  void run(
                    async () => {
                      setDetail(await actions.recount(count.id, [...recountIds]));
                      setRecountIds(new Set());
                    },
                    `${recountIds.size} ${recountIds.size === 1 ? "rad skickades" : "rader skickades"} på omräkning.`,
                    "Kunde inte skicka raderna på omräkning.",
                  )
                }
                disabled={busy || recountIds.size === 0}
              >
                Räkna om valda ({recountIds.size})
              </button>
              <button
                type="button"
                className="button primary"
                onClick={() => setConfirming("approve")}
                disabled={busy || block !== "" || confirming !== null}
                title={block || undefined}
              >
                Godkänn inventeringen
              </button>
              {block && <p className="part-picker-hint">{block}</p>}
            </>
          )}

          {mayCancel && (
            <button
              type="button"
              className="button ghost count-cancel"
              onClick={() => setConfirming("cancel")}
              disabled={busy || confirming !== null}
            >
              Avbryt inventeringen
            </button>
          )}

          {confirming && (
            <div
              ref={confirmRef}
              className="workshop-warning part-number-confirm"
              role="alertdialog"
              aria-label={confirming === "approve" ? "Bekräfta godkännande" : "Bekräfta avbrytande"}
              tabIndex={-1}
              onKeyDown={(event) => {
                if (event.key === "Escape" && !busy) setConfirming(null);
              }}
            >
              <p>
                {confirming === "approve"
                  ? approvalConfirmation(count)
                  : `Avbryt ${count.name}? Inget i lagret ändras och det som räknats sparas inte som en inventering. Beslutet kan inte ångras.`}
              </p>
              {confirming === "approve" && ownCount && <OwnCountReason value={ownReason} onChange={setOwnReason} />}
              <div className="row-actions">
                <button
                  type="button"
                  className={`button ${confirming === "approve" ? "primary" : "danger"}`}
                  onClick={() =>
                    confirming === "approve"
                      ? void run(
                          async () => setDetail(await actions.approve(count.id, ownCount ? ownReason.trim() : undefined)),
                          "Inventeringen är godkänd och lagret är justerat.",
                          "Kunde inte godkänna inventeringen.",
                        )
                      : void run(
                          async () => setDetail(await actions.cancel(count.id)),
                          "Inventeringen är avbruten.",
                          "Kunde inte avbryta inventeringen.",
                        )
                  }
                  disabled={busy || (confirming === "approve" && ownCount && !ownReason.trim())}
                >
                  {busy ? "Sparar..." : confirming === "approve" ? "Bekräfta godkännande" : "Bekräfta avbrytande"}
                </button>
                <button type="button" onClick={() => setConfirming(null)} disabled={busy}>
                  Tillbaka
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default StockCountView;
