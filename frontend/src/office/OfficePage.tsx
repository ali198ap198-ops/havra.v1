import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useLocation, useNavigate, useParams, useSearchParams } from "react-router";
import { ChevronRight, Plus, RefreshCw } from "lucide-react";
import { useApiQuery } from "../api/query";
import { OFFICE_PATHS, PATHS, jobPath, type OfficeView } from "../app/navigation";
import { workshopErrorMessage } from "../shared/messages";
import type { ApiRequest, StockLocation, WorkshopUser } from "../shared/types";
import { can } from "../shared/roles";
import JobView from "../field/JobView";
import CustomerPicker from "../shared/CustomerPicker";
import MachinePicker from "../shared/MachinePicker";
import { jobFields, matchesSearch } from "../shared/search";
import AttendancePanel from "./AttendancePanel";
import { FollowUpNotice } from "./StaffReportPanel";
import ErpPanel from "./ErpPanel";
import CustomersPanel from "./CustomersPanel";
import MachinesPanel from "./MachinesPanel";
import SchedulePanel from "./SchedulePanel";
import OpenHolds from "./OpenHolds";
import { activeMachines } from "./registryLogic";
import { PRIORITIES, PRIORITY_LABELS, flagsPriority, campaignText, campaignsFor, formatHours, officeGroups, plannedText, waitsFor } from "../shared/jobLogic";
import { todayIso } from "../shared/lots";
import type { Campaign, Customer, Job, Machine, Person, Priority, StockPart } from "../shared/jobTypes";
import type { ServiceTemplate } from "../shared/serviceTemplates";
import { buildUserDirectory, personName } from "../shared/utils";
import BriefingPanel from "../ai/BriefingPanel";
import Suggestions from "../ai/Suggestions";
import { hasAssistant } from "../ai/assistant";

type Props = {
  apiRequest: ApiRequest;
  currentUser: WorkshopUser;
  // The tab, from the address.
  view: OfficeView;
};

// One empty list for every query without an answer, so memos keep.
const NONE: never[] = [];
const LOAD_ERROR = "Kunde inte hämta arbetsordrarna.";

// Set by the page that sends the user here, e.g. after a new order.
type OfficeLocationState = { notice?: string } | null;

// Everything the office's lists show. Kept in the API client's cache, so
// coming back to a tab shows it at once while it is fetched again.
function useOfficeData() {
  const queries = {
    jobs: useApiQuery<Job[]>("/workshop/work-orders"),
    machines: useApiQuery<Machine[]>("/workshop/machines"),
    customers: useApiQuery<Customer[]>("/workshop/customers"),
    parts: useApiQuery<StockPart[]>("/workshop/parts"),
    technicians: useApiQuery<Person[]>("/workshop/technicians"),
    locations: useApiQuery<StockLocation[]>("/workshop/locations"),
    // Everyone, also those who no longer can sign in: whose job it is.
    users: useApiQuery<Person[]>("/workshop/users"),
  };
  const all = Object.values(queries);
  return {
    jobs: queries.jobs.data ?? NONE,
    machines: queries.machines.data ?? NONE,
    customers: queries.customers.data ?? NONE,
    parts: queries.parts.data ?? NONE,
    technicians: queries.technicians.data ?? NONE,
    locations: queries.locations.data ?? NONE,
    users: queries.users.data ?? NONE,
    loading: all.some((query) => query.loading),
    error: all.find((query) => query.error !== null)?.error ?? null,
    reload: () => all.forEach((query) => query.reload()),
  };
}

// The office: hand out jobs, invoice finished ones, keep customers and
// machine cards. Viewers see the lists read-only.
function OfficePage({ apiRequest, currentUser, view }: Props) {
  const plansJobs = can(currentUser.role, "manage_work_orders");
  const managesRegistry = can(currentUser.role, "manage_registry");
  const integrates = can(currentUser.role, "manage_integrations");
  const { jobs, machines, customers, parts, technicians, locations, users, loading, error: loadError, reload } = useOfficeData();
  const error = loadError !== null ? workshopErrorMessage(loadError, LOAD_ERROR) : "";
  const navigate = useNavigate();
  const params = useParams();
  const selected = params.jobId ?? null;
  const customerId = params.customerId ?? null;
  // The machine picked from a machine card's "Arbetsorder" button.
  const newJobMachine = useSearchParams()[0].get("maskin") ?? "";
  const notice = (useLocation().state as OfficeLocationState)?.notice ?? "";
  const [search, setSearch] = useState("");
  // On a phone the tabs slide sideways: keep the open one in view.
  const tabsRef = useRef<HTMLElement>(null);
  useEffect(() => {
    tabsRef.current?.querySelector('[aria-current="page"]')?.scrollIntoView({ block: "nearest", inline: "center" });
  }, [view, selected]);

  const machineById = useMemo(() => new Map(machines.map((m) => [m.id, m])), [machines]);
  const customerById = useMemo(() => new Map(customers.map((c) => [c.id, c])), [customers]);
  const directory = useMemo(() => buildUserDirectory(users), [users]);

  if (selected) {
    return (
      <JobView
        key={selected}
        apiRequest={apiRequest}
        currentUser={currentUser}
        jobId={selected}
        parts={parts}
        locations={locations}
        backLabel="Arbetsordrar"
        technicians={plansJobs ? technicians : undefined}
        machines={plansJobs ? machines : undefined}
        customers={customers}
        onBack={() => navigate(PATHS.workOrders)}
        onChanged={reload}
      />
    );
  }

  const describe = (job: Job) => {
    const machine = job.machine_id ? machineById.get(job.machine_id) : undefined;
    const customer = customerById.get(machine?.customer_id ?? job.customer_id ?? "");
    return { machine, customer };
  };

  // Every word anywhere: "c63", "2192" or "2192 c63" find MK 2192 C63.
  const matches = (job: Job) => {
    const { machine, customer } = describe(job);
    return matchesSearch(search, jobFields(job, machine, customer));
  };
  const searching = search.trim() !== "";
  const groups = officeGroups(jobs.filter(matches));
  const today = todayIso();

  const row = (job: Job) => {
    const { machine, customer } = describe(job);
    const planned = plannedText(job, today);
    return (
      <li key={job.id}>
        <button type="button" className="job-list-item" onClick={() => navigate(jobPath(currentUser.role, job.id))}>
          <span className="job-list-main">
            <span className="job-row spread">
              <strong>
                {job.order_number} · {customer?.name ?? "Ingen kund"}
              </strong>
            </span>
            <span>
              {machine ? `${machine.machine_number} · ${machine.model}` : job.kind === "phone_support" ? "Samtal" : "Ingen maskin"}
              {job.description ? ` – ${job.description}` : ""}
            </span>
            <span className="job-muted">
              {flagsPriority(job.priority) && (
                <span className={`priority-pill ${job.priority}`}>{PRIORITY_LABELS[job.priority]}</span>
              )}{" "}
              {job.assigned_to ? (directory.get(job.assigned_to) ?? "Okänd användare") : "Ej tilldelad"}
              {planned && <span className={planned.late ? "job-late" : undefined}> · {planned.text.toLowerCase()}</span>}
              {job.billed_hours ? ` · ${formatHours(job.billed_hours)}` : ""}
              {waitsFor(job) && <span className="job-late"> · väntar på {waitsFor(job)}</span>}
            </span>
          </span>
          <ChevronRight size={20} aria-hidden="true" />
        </button>
      </li>
    );
  };

  const section = (title: string, list: Job[], empty: string, hint?: string) => (
    <>
      <div className="job-list-heading">
        <h2 className="job-subhead">
          {title} <span className="count">{list.length}</span>
        </h2>
        {hint && list.length > 0 && <p className="job-note">{hint}</p>}
      </div>
      <ul className="job-list job-lines">{list.length ? list.map(row) : <li className="job-empty">{empty}</li>}</ul>
    </>
  );

  const tabs: [OfficeView, string][] = [
    ["orders", "Översikt"],
    ["schedule", "Schema"],
    ...(plansJobs ? ([["time", "Tidrapport"]] as [OfficeView, string][]) : []),
    ...(plansJobs ? ([["new", "Ny arbetsorder"]] as [OfficeView, string][]) : []),
    ["registry", "Kunder"],
    ["machines", "Maskiner"],
    ...(integrates ? ([["pyramid", "Pyramid"]] as [OfficeView, string][]) : []),
  ];

  return (
    <div className={`job-page wide${view === "schedule" || view === "time" ? " full" : ""}`}>
      <div className="office-head">
        <div className="job-row spread">
          <h1>{view === "orders" || view === "new" ? "Arbetsordrar" : tabs.find(([id]) => id === view)?.[1]}</h1>
          <button type="button" className="button ghost" onClick={reload} aria-label="Uppdatera">
            <RefreshCw size={18} />
          </button>
        </div>

        <nav className="segmented page-tabs" aria-label="Kontoret" ref={tabsRef}>
          {tabs.map(([id, label]) => (
            <Link key={id} to={OFFICE_PATHS[id]} aria-current={view === id ? "page" : undefined}>
              {id === "new" && <Plus size={16} aria-hidden="true" />} {label}
            </Link>
          ))}
        </nav>
      </div>

      {(error || notice) && (
        <p className={error ? "job-error" : "job-success"} role="status">
          {error || notice}
        </p>
      )}

      {loading ? (
        <p className="job-note">Hämtar...</p>
      ) : view === "orders" ? (
        <>
          {hasAssistant(currentUser.role) && <BriefingPanel />}
          {hasAssistant(currentUser.role) && <Suggestions area="office" />}
          {can(currentUser.role, "view_staff_report") && <FollowUpNotice />}
          <input
            className="job-search"
            type="search"
            value={search}
            onChange={(event) => setSearch(event.target.value)}
            placeholder="Sök kund, maskin eller order"
            aria-label="Sök arbetsorder"
          />
          {section(
            "Klara för granskning",
            groups.toReview,
            "Inget väntar på granskning.",
            plansJobs ? "Teknikern är klar. Öppna ordern, kontrollera den och godkänn, eller be om komplettering." : undefined,
          )}
          {groups.returned.length > 0 &&
            section("Behöver komplettering", groups.returned, "", "Ligger hos teknikern med kontorets kommentar.")}
          {section(
            "Klara för fakturering",
            groups.toInvoice,
            "Inget väntar på fakturering.",
            plansJobs ? "Öppna en order för att se underlaget, kopiera det och markera den fakturerad." : undefined,
          )}
          {groups.onHold.length > 0 &&
            section(
              "Godkända men väntar",
              groups.onHold,
              "",
              "Faktureras när leverantörens faktura eller de orderlagda delarna har kommit.",
            )}
          {!searching && <OpenHolds role={currentUser.role} />}
          {section("Pågår", groups.active, "Inga jobb pågår.")}
          {section("Ej påbörjade", groups.waiting, "Inga nya jobb.")}
          {section("Senast fakturerade", groups.invoiced, "Inget fakturerat ännu.")}
        </>
      ) : view === "new" && plansJobs ? (
        <NewJobForm
          key={newJobMachine}
          initialMachine={newJobMachine}
          apiRequest={apiRequest}
          machines={activeMachines(machines, customers, null)}
          customers={customers}
          customerById={customerById}
          technicians={technicians}
          onCreated={(job) =>
            navigate(PATHS.workOrders, { state: { notice: `Arbetsorder ${job.order_number} är skapad.` } satisfies OfficeLocationState })
          }
        />
      ) : view === "pyramid" && integrates ? (
        <ErpPanel apiRequest={apiRequest} currentUser={currentUser} />
      ) : view === "time" && plansJobs ? (
        <AttendancePanel apiRequest={apiRequest} currentUser={currentUser} />
      ) : view === "schedule" ? (
        <SchedulePanel
          apiRequest={apiRequest}
          role={currentUser.role}
          canPlan={plansJobs}
          jobs={jobs}
          machines={machines}
          customers={customers}
          technicians={technicians}
          directory={directory}
        />
      ) : view === "machines" ? (
        <MachinesPanel
          apiRequest={apiRequest}
          canEdit={managesRegistry}
          canPlan={plansJobs}
          customers={customers}
          machines={machines}
          onChanged={reload}
          onNewJob={(machineId) => navigate(`${PATHS.newWorkOrder}?maskin=${encodeURIComponent(machineId)}`)}
        />
      ) : (
        <CustomersPanel
          apiRequest={apiRequest}
          canEdit={managesRegistry}
          canPlan={plansJobs}
          customers={customers}
          machines={machines}
          jobs={jobs}
          customerId={customerId}
          onChanged={reload}
          onNewJob={(machineId) => navigate(`${PATHS.newWorkOrder}?maskin=${encodeURIComponent(machineId)}`)}
        />
      )}
    </div>
  );
}

function NewJobForm({
  initialMachine,
  apiRequest,
  machines,
  customers,
  customerById,
  technicians,
  onCreated,
}: {
  initialMachine: string;
  apiRequest: ApiRequest;
  // Machines that can get a new order, sorted.
  machines: Machine[];
  customers: Customer[];
  customerById: Map<string, Customer>;
  technicians: Person[];
  onCreated: (job: Job) => void | Promise<void>;
}) {
  const [machineId, setMachineId] = useState(initialMachine);
  // Only for an order without a machine; a machine brings its owner.
  const [customerId, setCustomerId] = useState("");
  const [description, setDescription] = useState("");
  const [assignee, setAssignee] = useState("");
  const [priority, setPriority] = useState<Priority>("normal");
  const [plannedDate, setPlannedDate] = useState("");
  const [reference, setReference] = useState("");
  const campaigns = campaignsFor(useApiQuery<Campaign[]>("/workshop/campaigns").data ?? NONE, todayIso());
  const [campaignId, setCampaignId] = useState("");
  const templates = useApiQuery<ServiceTemplate[]>("/workshop/service-templates").data ?? NONE;
  const [templateId, setTemplateId] = useState("");
  // Looked up when the description is written, not for every letter.
  const [described, setDescribed] = useState("");
  const suggested =
    useApiQuery<ServiceTemplate[]>(
      templates.length > 0 && described
        ? `/workshop/service-templates/suggested?${new URLSearchParams({ text: described, ...(machineId ? { machine_id: machineId } : {}) }).toString()}`
        : null,
    ).data ?? NONE;
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const customer = machineId ? customerById.get(machines.find((m) => m.id === machineId)?.customer_id ?? "") : undefined;

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!machineId && !customerId && !description.trim()) {
      setError("Välj en maskin eller en kund, eller skriv vad som ska göras.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const job = (await apiRequest("/workshop/work-orders", {
        method: "POST",
        body: JSON.stringify({
          machine_id: machineId || null,
          customer_id: machineId ? null : customerId || null,
          description: description.trim() || null,
          assigned_to: assignee || null,
          priority,
          planned_date: plannedDate || null,
          customer_reference: reference.trim() || null,
          campaign_id: campaignId || null,
          template_id: templateId || null,
        }),
      })) as Job;
      await onCreated(job);
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte skapa arbetsordern."));
    } finally {
      setBusy(false);
    }
  }

  return (
    <form className="job-card job-form" onSubmit={submit}>
      <h2>Ny arbetsorder</h2>
      <p className="job-note">Ordernumret sätts automatiskt. Kund och adress följer med maskinen. Finns ingen maskin väljer du kunden.</p>
      <div className="job-field">
        <span>Maskin</span>
        <MachinePicker machines={machines} customerById={customerById} value={machineId} onChange={setMachineId} />
      </div>
      {!machineId && (
        <div className="job-field">
          <span>Kund</span>
          <CustomerPicker customers={customers} value={customerId} onChange={setCustomerId} />
          {!customerId && <p className="job-note">Utan kund går ordern att göra men inte att fakturera. Du kan välja kunden senare.</p>}
        </div>
      )}
      {customer && (
        <p className="job-note">
          {customer.name}
          {customer.phone ? `, ${customer.phone}` : ""}
          {customer.address ? `, ${customer.address}` : ""}
        </p>
      )}
      <label className="job-field">
        <span>Uppdrag</span>
        <textarea
          rows={3}
          value={description}
          onChange={(event) => setDescription(event.target.value)}
          onBlur={() => setDescribed(description.trim().slice(0, 2000))}
          placeholder="Vad ska göras? T.ex. 500-timmarsservice, läcker hydraulolja."
        />
      </label>
      {templates.length > 0 && (
        <div className="job-field">
          <label className="job-field">
            <span>Servicemall (valfri)</span>
            <select value={templateId} onChange={(event) => setTemplateId(event.target.value)}>
              <option value="">Ingen mall</option>
              {templates.map((template) => (
                <option key={template.id} value={template.id}>
                  {template.name}
                </option>
              ))}
            </select>
          </label>
          {!templateId && suggested.length > 0 && (
            <p className="job-note">
              Passar uppdraget:{" "}
              {suggested.map((template) => (
                <button key={template.id} type="button" className="button secondary small" onClick={() => setTemplateId(template.id)}>
                  Använd {template.name}
                </button>
              ))}
            </p>
          )}
          {templateId && <p className="job-note">Mallens material planeras på ordern, och kontrollpunkterna läggs till.</p>}
        </div>
      )}
      <label className="job-field">
        <span>Tekniker</span>
        <select value={assignee} onChange={(event) => setAssignee(event.target.value)}>
          <option value="">Ej tilldelad (ledigt jobb)</option>
          {technicians.map((person) => (
            <option key={person.id} value={person.id}>
              {personName(person.email)}
            </option>
          ))}
        </select>
      </label>
      <div className="job-row">
        <label className="job-field grow">
          <span>Prioritet</span>
          <select value={priority} onChange={(event) => setPriority(event.target.value as Priority)}>
            {PRIORITIES.map((option) => (
              <option key={option} value={option}>
                {PRIORITY_LABELS[option]}
              </option>
            ))}
          </select>
        </label>
        <label className="job-field grow">
          <span>Planerad dag (valfri)</span>
          <input type="date" value={plannedDate} onChange={(event) => setPlannedDate(event.target.value)} />
        </label>
      </div>
      <label className="job-field">
        <span>Er referens (valfri)</span>
        <input
          value={reference}
          maxLength={100}
          onChange={(event) => setReference(event.target.value)}
          placeholder="Namn, rekvisition eller ordernr"
        />
        <span className="job-note">Står på fakturaunderlaget.</span>
      </label>
      {campaigns.map((campaign) => (
        <label key={campaign.id} className="job-check">
          <input
            type="checkbox"
            checked={campaignId === campaign.id}
            onChange={(event) => setCampaignId(event.target.checked ? campaign.id : "")}
          />
          {campaign.name}, {campaignText(campaign)}
        </label>
      ))}
      {error && <p className="job-error">{error}</p>}
      <button type="submit" className="button primary big" disabled={busy}>
        Skapa arbetsorder
      </button>
    </form>
  );
}

export default OfficePage;
