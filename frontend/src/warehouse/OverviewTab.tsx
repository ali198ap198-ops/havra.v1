import { useMemo } from "react";
import { Link } from "react-router";
import {
  AlertTriangle,
  ArrowDownToLine,
  ArrowLeftRight,
  ArrowUpFromLine,
  ChevronDown,
  CircleAlert,
  CircleCheck,
  Clock,
  FileUp,
  ListChecks,
  PackagePlus,
  Plus,
  Wrench,
  type LucideIcon,
} from "lucide-react";
import type {
  Chemical,
  Part,
  PurchaseOrder,
  Reconciliation,
  StockCountSummary,
  StockLocation,
  StockLot,
  StockMovement,
  StockReceipt,
  WorkOrder,
  WorkshopUser,
} from "../shared/types";
import { useApiQuery } from "../api/query";
import { formatDateTime, userLabel } from "../shared/utils";
import { useUserDirectory } from "../shared/userDirectory";
import { can } from "../shared/roles";
import { formatMoney } from "../shared/jobLogic";
import { EXPIRY_WARNING_DAYS, todayIso } from "../shared/lots";
import { workshopErrorMessage } from "../shared/messages";
import { PATHS, maySetUp, partPath, warehousePath } from "../app/navigation";
import { hasAssistant } from "../ai/assistant";
import Suggestions from "../ai/Suggestions";
import Insights from "./Insights";
import LagerSearch from "./LagerSearch";
import { countedProgress } from "./stockCounts";
import {
  attention,
  countPath,
  lowStockParts,
  pendingReconciliations,
  stockEvents,
  stockValue,
  type Attention,
  type StockEvent,
} from "./overview";

type OverviewTabProps = {
  workOrders: WorkOrder[];
  parts: Part[];
  locations: StockLocation[];
  partsById: Map<string, Part>;
  locationsById: Map<string, StockLocation>;
  receipts: StockReceipt[];
  reconciliations: Reconciliation[];
  stockCounts: StockCountSummary[];
  // Lots in stock with a best-before date within EXPIRY_WARNING_DAYS (or
  // passed), first expired first.
  expiringLots: StockLot[];
  currentUser: WorkshopUser;
};

// Lists on the overview are short; the full lists are one click away.
const LIST_LIMIT = 8;
const EVENTS_SHOWN = 10;

const TONE_ICONS: Record<Attention["tone"], LucideIcon> = { danger: CircleAlert, warning: AlertTriangle, info: Clock };
const TONE_LABELS: Record<Attention["tone"], string> = { danger: "Bråttom", warning: "Att göra", info: "Tänk på" };
const EVENT_ICONS: Record<StockEvent["tone"], LucideIcon> = {
  in: ArrowDownToLine,
  out: ArrowUpFromLine,
  move: ArrowLeftRight,
  count: ListChecks,
};

function Kpi({ label, value, hint, to, tone }: { label: string; value: string; hint: string; to: string; tone?: "warning" | "danger" }) {
  return (
    <Link className={`wh-kpi${tone ? ` ${tone}` : ""}`} to={to}>
      <span className="wh-kpi-label">{label}</span>
      <span className="wh-kpi-value">{value}</span>
      <span className="wh-kpi-hint">{hint}</span>
    </Link>
  );
}

function AttentionRow({ row }: { row: Attention }) {
  const Icon = TONE_ICONS[row.tone];
  return (
    <li className={`wh-attention ${row.tone}`}>
      <details>
        <summary>
          <Icon size={18} aria-hidden="true" />
          <span className="wh-attention-text">
            <strong>{row.title}</strong>
            <span>{row.detail}</span>
          </span>
          <span className="wh-tone">{TONE_LABELS[row.tone]}</span>
          <ChevronDown size={16} aria-hidden="true" className="wh-chevron" />
        </summary>
        <ul>
          {row.items.slice(0, LIST_LIMIT).map((item) => (
            <li key={item.id}>
              <Link to={item.path}>{item.name}</Link>
              <span>{item.note}</span>
            </li>
          ))}
          {row.items.length > LIST_LIMIT && <li className="wh-muted">och {row.items.length - LIST_LIMIT} till</li>}
        </ul>
      </details>
      <Link className="button secondary small" to={row.path}>
        {row.action}
      </Link>
    </li>
  );
}

/** The start page of the warehouse: find something, how the stock is, what
 * needs doing first, and what just happened. */
function OverviewTab({
  workOrders,
  parts,
  locations,
  partsById,
  locationsById,
  receipts,
  reconciliations,
  stockCounts,
  expiringLots,
  currentUser,
}: OverviewTabProps) {
  const today = todayIso();
  const { role } = currentUser;
  const userDirectory = useUserDirectory();
  const ledger = useApiQuery<StockMovement[]>("/workshop/stock-movements?limit=100");
  const purchaseOrders = useApiQuery<PurchaseOrder[]>("/workshop/purchase-orders?status=ordered").data;
  const chemicals = useApiQuery<Chemical[]>("/workshop/chemicals").data;

  const rows = useMemo(
    () => attention({ parts, locationsById, expiringLots, reconciliations, stockCounts, purchaseOrders: purchaseOrders ?? [], chemicals, today }),
    [parts, locationsById, expiringLots, reconciliations, stockCounts, purchaseOrders, chemicals, today],
  );
  const events = useMemo(
    () => stockEvents({ movements: ledger.data ?? [], partsById, locationsById, workOrders, receipts, stockCounts }, EVENTS_SHOWN),
    [ledger.data, partsById, locationsById, workOrders, receipts, stockCounts],
  );
  const value = useMemo(() => stockValue(parts), [parts]);
  const inStock = parts.filter((part) => part.stock_quantity > 0).length;
  const low = lowStockParts(parts).length;
  const counting = stockCounts.filter((count) => count.status === "counting");
  const inReview = stockCounts.filter((count) => count.status === "review").length;
  const toReview = inReview + pendingReconciliations(reconciliations).length;
  const expired = rows.find((row) => row.key === "expired")?.items.length ?? 0;
  const seesPrices = can(role, "view_prices");

  const shortcuts: { label: string; to: string; icon: LucideIcon; show: boolean }[] = [
    { label: "Ta emot varor", to: warehousePath("receipts"), icon: PackagePlus, show: can(role, "receive_goods") },
    { label: "Uttag till jobb", to: warehousePath("withdrawals"), icon: Wrench, show: can(role, "work_on_jobs") },
    { label: "Flytta varor", to: warehousePath("transfers"), icon: ArrowLeftRight, show: can(role, "move_stock") },
    { label: "Ny artikel", to: `${warehousePath("parts")}?ny=1`, icon: Plus, show: can(role, "manage_parts") },
    { label: "Importera från fil", to: PATHS.setup, icon: FileUp, show: maySetUp(role) },
  ];
  const visibleShortcuts = shortcuts.filter((item) => item.show);

  return (
    <div className="wh-overview">
      <LagerSearch parts={parts} locations={locations} />

      <div className="wh-kpis">
        <Kpi label="Artiklar" value={String(parts.length)} hint={`${inStock} finns i lager`} to={warehousePath("parts")} />
        {seesPrices && (
          <Kpi
            label="Lagervärde"
            value={formatMoney(Math.round(value.value))}
            hint={value.withoutPrice > 0 ? `${value.withoutPrice} saknar inköpspris` : "till inköpspris"}
            to={warehousePath("reports")}
          />
        )}
        <Kpi
          label="Pågående inventeringar"
          value={String(counting.length)}
          hint={counting.length > 0 ? "räknas just nu" : "ingen räknar nu"}
          to={warehousePath("stock-counts")}
        />
        <Kpi
          label="Att granska"
          value={String(toReview)}
          hint={toReview > 0 ? "väntar på beslut" : "allt är granskat"}
          to={warehousePath(inReview > 0 || toReview === 0 ? "stock-counts" : "reconciliations")}
          tone={toReview > 0 ? "warning" : undefined}
        />
        <Kpi
          label="Slut eller under minimum"
          value={String(low)}
          hint={low > 0 ? "behöver beställas" : "allt finns hemma"}
          to={`${warehousePath("parts")}?visa=under-min`}
          tone={low > 0 ? "warning" : undefined}
        />
        <Kpi
          label="Bäst före"
          value={String(expiringLots.length)}
          hint={expired > 0 ? `${expired} har gått ut` : `går ut inom ${EXPIRY_WARNING_DAYS} dagar`}
          to={`${warehousePath("parts")}?visa=utgangna`}
          tone={expired > 0 ? "danger" : expiringLots.length > 0 ? "warning" : undefined}
        />
      </div>

      <div className="wh-columns">
        <div className="wh-main">
          <section className="card" aria-labelledby="wh-attention-title">
            <div className="wh-card-head">
              <h2 id="wh-attention-title">Kräver åtgärd</h2>
              {seesPrices && <Link to={PATHS.deviations}>Alla avvikelser</Link>}
            </div>
            {rows.length === 0 ? (
              <p className="wh-calm">
                <CircleCheck size={18} aria-hidden="true" /> Inget behöver göras i lagret just nu.
              </p>
            ) : (
              <ul className="wh-attention-list">
                {rows.map((row) => (
                  <AttentionRow key={row.key} row={row} />
                ))}
              </ul>
            )}
          </section>

          <section className="card" aria-labelledby="wh-events-title">
            <div className="wh-card-head">
              <h2 id="wh-events-title">Senaste lagerhändelser</h2>
              <Link to={warehousePath("reports")}>Alla händelser</Link>
            </div>
            {ledger.error !== null && !ledger.data ? (
              <div className="document-error">{workshopErrorMessage(ledger.error, "Kunde inte hämta händelserna.")}</div>
            ) : !ledger.data ? (
              <p className="wh-muted">Hämtar händelser...</p>
            ) : events.length === 0 ? (
              <p className="wh-muted">Inget har hänt i lagret än. Inleveranser, uttag och flyttar visas här.</p>
            ) : (
              <ol className="wh-events">
                {events.map((event) => {
                  const Icon = EVENT_ICONS[event.tone];
                  return (
                    <li key={event.id}>
                      <span className={`wh-event-icon ${event.tone}`}>
                        <Icon size={15} aria-hidden="true" />
                      </span>
                      <span className="wh-event-what">
                        <span>
                          <strong>{event.label}</strong>{" "}
                          {event.partId ? <Link to={partPath(event.partId)}>{event.what}</Link> : event.what}
                        </span>
                        <span className="wh-muted">
                          {[event.place, event.reference, event.userId ? userLabel(event.userId, currentUser, userDirectory) : "Systemet"]
                            .filter(Boolean)
                            .join(", ")}
                        </span>
                      </span>
                      <span className="wh-event-amount">{event.quantity}</span>
                      <time dateTime={event.at}>{formatDateTime(event.at)}</time>
                    </li>
                  );
                })}
              </ol>
            )}
          </section>
        </div>

        <div className="wh-side">
          {counting.length > 0 && (
            <section className="card" aria-labelledby="wh-counting-title">
              <h2 id="wh-counting-title">Räknas just nu</h2>
              <ul className="wh-counting">
                {counting.map((count) => {
                  const progress = countedProgress(count);
                  return (
                    <li key={count.id}>
                      <Link to={countPath(count.id)}>{count.name}</Link>
                      <progress max={Math.max(count.line_count, 1)} value={count.counted_count} aria-label={count.name} />
                      <span className="wh-muted">
                        {count.counted_count} av {count.line_count} rader, {Math.round(progress.share * 100)} %
                      </span>
                    </li>
                  );
                })}
              </ul>
            </section>
          )}
          {visibleShortcuts.length > 0 && (
            <section className="card" aria-labelledby="wh-quick-title">
              <h2 id="wh-quick-title">Snabbåtgärder</h2>
              <div className="wh-quick">
                {visibleShortcuts.map(({ label, to, icon: Icon }) => (
                  <Link key={label} to={to}>
                    <Icon size={17} aria-hidden="true" /> {label}
                  </Link>
                ))}
              </div>
            </section>
          )}
          {hasAssistant(role) && <Suggestions area="warehouse" />}
        </div>
      </div>

      {seesPrices && <Insights />}
    </div>
  );
}

export default OverviewTab;
