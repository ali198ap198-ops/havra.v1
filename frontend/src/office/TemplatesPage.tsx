import { useState, type FormEvent } from "react";
import { Plus, X } from "lucide-react";
import { useApiClient, useApiQuery } from "../api/query";
import { workshopErrorMessage } from "../shared/messages";
import { formatQuantity } from "../shared/quantities";
import {
  TEMPLATE_BILLING_LABELS,
  TEMPLATE_PRESETS,
  emptyForm,
  templateForm,
  templatePayload,
  type PartRow,
  type ServiceTemplate,
  type TemplateBilling,
  type TemplateForm,
} from "../shared/serviceTemplates";
import type { Part } from "../shared/types";
import PartPicker from "../warehouse/PartPicker";

type Editing = { id: string | null; form: TemplateForm };

const NO_PARTS: Part[] = [];

// "Servicemallar" under Inställningar, Fakturering: what each kind of job
// takes in material, time and checks. Chosen when an order is made.
function TemplatesPage() {
  const { request } = useApiClient();
  const query = useApiQuery<ServiceTemplate[]>("/workshop/service-templates");
  const parts = useApiQuery<Part[]>("/workshop/parts").data ?? NO_PARTS;
  const [editing, setEditing] = useState<Editing | null>(null);
  const [archiving, setArchiving] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const templates = query.data ?? [];
  const taken = new Set(templates.map((template) => template.name.toLowerCase()));
  const wholeUnits = (partId: string) => parts.find((part) => part.id === partId)?.whole_units ?? true;

  async function send(path: string, method: "POST" | "PUT", body: unknown, success: string) {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await request(path, { method, ...(body ? { body: JSON.stringify(body) } : {}) });
      setEditing(null);
      setArchiving(null);
      setNotice(success);
    } catch (err) {
      setError(workshopErrorMessage(err, "Kunde inte spara mallen."));
    } finally {
      setBusy(false);
    }
  }

  const open = (next: Editing) => {
    setNotice("");
    setError("");
    setEditing(next);
  };

  return (
    <div className="company-page templates-page">
      <p className="job-note">
        En mall lägger rätt material och kontrollpunkter på ordern när du skapar den. När jobbet är klart jämförs den med det som
        registrerades, så att glömt material syns före fakturan.
      </p>
      {notice && (
        <p className="job-note ok" role="status">
          {notice}
        </p>
      )}
      {(error || query.error !== null) && <p className="job-error">{error || workshopErrorMessage(query.error, "Kunde inte hämta mallarna.")}</p>}

      {editing ? (
        <Editor
          key={editing.id ?? "new"}
          start={editing}
          parts={parts}
          busy={busy}
          onSave={(body) =>
            void send(
              editing.id ? `/workshop/service-templates/${editing.id}` : "/workshop/service-templates",
              editing.id ? "PUT" : "POST",
              body,
              "Mallen är sparad. Order som redan har den ändras inte.",
            )
          }
          onCancel={() => setEditing(null)}
        />
      ) : (
        <>
          {templates.map((template) => (
            <section key={template.id} className="job-card" aria-label={template.name}>
              <div className="job-row spread">
                <h2>{template.name}</h2>
                <button type="button" className="link-button" onClick={() => open({ id: template.id, form: templateForm(template, wholeUnits) })}>
                  Ändra
                </button>
              </div>
              <p className="job-note">
                {[
                  template.interval_hours && `Var ${template.interval_hours}:e timme`,
                  template.machines.length > 0 && template.machines.join(", "),
                  template.expected_hours && `Beräknad tid ${String(Number(template.expected_hours)).replace(".", ",")} h`,
                  TEMPLATE_BILLING_LABELS[template.billing],
                ]
                  .filter(Boolean)
                  .join(" · ")}
              </p>
              {template.description && <p>{template.description}</p>}
              {template.parts.length > 0 ? (
                <ul className="planned-list">
                  {template.parts.map((part) => (
                    <li key={part.part_id}>
                      <span>
                        <strong>{part.name}</strong> <small className="job-muted">{part.article_number}</small>
                        {part.alternatives.length > 0 && (
                          <small className="job-muted"> eller {part.alternatives.map((other) => other.article_number).join(", ")}</small>
                        )}
                      </span>
                      <span>{formatQuantity(part.quantity, part.unit)}</span>
                    </li>
                  ))}
                </ul>
              ) : (
                <p className="job-note warn">Mallen har inget material än. Då kan den inte visa vad som är glömt.</p>
              )}
              {template.checkpoints.length > 0 && <p className="job-note">Kontroll: {template.checkpoints.join(", ")}</p>}
              {archiving === template.id ? (
                <div className="job-row wrap">
                  <span>Ta bort {template.name}? Order som har mallen behåller den.</span>
                  <button
                    type="button"
                    className="button danger"
                    disabled={busy}
                    onClick={() => void send(`/workshop/service-templates/${template.id}/archive`, "POST", null, "Mallen är borttagen.")}
                  >
                    Ja, ta bort
                  </button>
                  <button type="button" className="button ghost" onClick={() => setArchiving(null)}>
                    Avbryt
                  </button>
                </div>
              ) : (
                <button type="button" className="link-button" onClick={() => setArchiving(template.id)}>
                  Ta bort mallen
                </button>
              )}
            </section>
          ))}
          <section className="job-card">
            <h2>Ny servicemall</h2>
            <p className="job-note">Börja från ett vanligt jobb eller från en tom mall. Du väljer själv artiklarna ur ert register.</p>
            <div className="job-row wrap">
              {TEMPLATE_PRESETS.filter((preset) => !taken.has(preset.name.toLowerCase())).map((preset) => (
                <button key={preset.name} type="button" className="button secondary" onClick={() => open({ id: null, form: emptyForm(preset) })}>
                  {preset.name}
                </button>
              ))}
              <button type="button" className="button secondary" onClick={() => open({ id: null, form: emptyForm() })}>
                <Plus size={18} aria-hidden="true" /> Tom mall
              </button>
            </div>
          </section>
        </>
      )}
    </div>
  );
}

function Editor({
  start,
  parts,
  busy,
  onSave,
  onCancel,
}: {
  start: Editing;
  parts: Part[];
  busy: boolean;
  onSave: (body: Record<string, unknown>) => void;
  onCancel: () => void;
}) {
  const [form, setForm] = useState(start.form);
  const [problem, setProblem] = useState("");
  // The part another one may replace, while that one is chosen.
  const [replacing, setReplacing] = useState<string | null>(null);
  const set = (change: Partial<TemplateForm>) => {
    setProblem("");
    setForm((before) => ({ ...before, ...change }));
  };
  const row = (part: Part): PartRow => ({
    part: { id: part.id, article_number: part.article_number, name: part.name, unit: part.unit, whole_units: part.whole_units },
    amount: "1",
    alternatives: [],
  });
  const update = (partId: string, change: (row: PartRow) => PartRow) =>
    set({ parts: form.parts.map((each) => (each.part.id === partId ? change(each) : each)) });

  function submit(event: FormEvent) {
    event.preventDefault();
    const payload = templatePayload(form);
    if ("problem" in payload) setProblem(payload.problem);
    else if (!busy) onSave(payload.body);
  }

  const amount = (each: PartRow, onChange: (amount: string) => void) => (
    <label className="template-amount">
      <input value={each.amount} inputMode="decimal" aria-label={`Antal ${each.part.article_number}`} onChange={(event) => onChange(event.target.value)} />
      {each.part.unit}
    </label>
  );

  return (
    <form className="job-card job-form" onSubmit={submit}>
      <h2>{start.id ? `Ändra ${start.form.name}` : "Ny servicemall"}</h2>
      <div className="form-grid">
        <label className="job-field">
          <span>Namn</span>
          <input value={form.name} maxLength={100} autoFocus onChange={(event) => set({ name: event.target.value })} />
        </label>
        <label className="job-field">
          <span>Serviceintervall i timmar (valfritt)</span>
          <input value={form.interval} inputMode="numeric" placeholder="T.ex. 1000" onChange={(event) => set({ interval: event.target.value })} />
        </label>
        <label className="job-field">
          <span>Beräknad arbetstid i timmar (valfri)</span>
          <input value={form.hours} inputMode="decimal" placeholder="T.ex. 3,5" onChange={(event) => set({ hours: event.target.value })} />
        </label>
        <label className="job-field">
          <span>Debitering</span>
          <select value={form.billing} onChange={(event) => set({ billing: event.target.value as TemplateBilling })}>
            {Object.entries(TEMPLATE_BILLING_LABELS).map(([value, label]) => (
              <option key={value} value={value}>
                {label}
              </option>
            ))}
          </select>
        </label>
        <label className="job-field">
          <span>Ord i uppdraget som passar mallen</span>
          <input value={form.keywords} placeholder="T.ex. oljebyte, byta olja" onChange={(event) => set({ keywords: event.target.value })} />
        </label>
        <label className="job-field">
          <span>Bara för modeller (valfritt)</span>
          <input value={form.machines} placeholder="Tomt: alla maskiner" onChange={(event) => set({ machines: event.target.value })} />
        </label>
      </div>
      {form.billing !== "normal" && (
        <p className="job-note">Glömt material räknas då inte som missad debitering. Det avtalade priset lägger du själv på ordern.</p>
      )}
      <label className="job-field">
        <span>Beskrivning (valfri)</span>
        <textarea rows={2} maxLength={2000} value={form.description} onChange={(event) => set({ description: event.target.value })} />
      </label>
      <label className="job-field">
        <span>Kontrollpunkter, en per rad</span>
        <textarea rows={4} value={form.checkpoints} onChange={(event) => set({ checkpoints: event.target.value })} />
      </label>

      <h3>Material</h3>
      {form.parts.length > 0 && (
        <ul className="planned-list template-parts">
          {form.parts.map((each) => (
            <li key={each.part.id}>
              <span className="template-part">
                <strong>{each.part.name}</strong> <small className="job-muted">{each.part.article_number}</small>
              </span>
              {amount(each, (value) => update(each.part.id, (before) => ({ ...before, amount: value })))}
              <button type="button" className="link-button" onClick={() => setReplacing(replacing === each.part.id ? null : each.part.id)}>
                Alternativ artikel
              </button>
              <button
                type="button"
                className="icon-button"
                aria-label={`Ta bort ${each.part.article_number}`}
                onClick={() => set({ parts: form.parts.filter((other) => other !== each) })}
              >
                <X size={16} aria-hidden="true" />
              </button>
              {each.alternatives.map((other) => (
                <span key={other.part.id} className="template-alternative">
                  eller {other.part.name} <small className="job-muted">{other.part.article_number}</small>
                  {amount(other, (value) =>
                    update(each.part.id, (before) => ({
                      ...before,
                      alternatives: before.alternatives.map((alt) => (alt.part.id === other.part.id ? { ...alt, amount: value } : alt)),
                    })),
                  )}
                  <button
                    type="button"
                    className="icon-button"
                    aria-label={`Ta bort ${other.part.article_number}`}
                    onClick={() => update(each.part.id, (before) => ({ ...before, alternatives: before.alternatives.filter((alt) => alt !== other) }))}
                  >
                    <X size={16} aria-hidden="true" />
                  </button>
                </span>
              ))}
              {replacing === each.part.id && (
                <div className="template-alternative">
                  <PartPicker
                    parts={parts}
                    selectedPart={null}
                    onSelect={(part) => {
                      if (!part) return;
                      update(each.part.id, (before) => ({ ...before, alternatives: [...before.alternatives, row(part)] }));
                      setReplacing(null);
                    }}
                  />
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <div className="job-field">
        <span>Lägg till artikel</span>
        <PartPicker parts={parts} selectedPart={null} onSelect={(part) => part && set({ parts: [...form.parts, row(part)] })} />
      </div>
      {problem && <p className="job-error">{problem}</p>}
      <div className="job-row wrap">
        <button type="submit" className="button primary" disabled={busy}>
          Spara mallen
        </button>
        <button type="button" className="button ghost" onClick={onCancel}>
          Avbryt
        </button>
      </div>
    </form>
  );
}

export default TemplatesPage;
