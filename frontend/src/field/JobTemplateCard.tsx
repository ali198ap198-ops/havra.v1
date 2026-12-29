import { useApiQuery } from "../api/query";
import type { JobDetail } from "../shared/jobTypes";
import type { ServiceTemplate } from "../shared/serviceTemplates";
import { formatDateTime, userLabel, type UserDirectory } from "../shared/utils";
import type { WorkshopUser } from "../shared/types";
import type { Act } from "../deviations/MaterialActions";

type Props = {
  detail: JobDetail;
  jobPath: string;
  // The office chooses the template of an open job.
  mayChoose: boolean;
  mayTick: boolean;
  busy: boolean;
  currentUser: WorkshopUser;
  directory: UserDirectory;
  request: (path: string, options: RequestInit) => Promise<unknown>;
  act: Act;
};

const NONE: ServiceTemplate[] = [];

// The service template the job follows, and its check points to tick off.
function JobTemplateCard({ detail, jobPath, mayChoose, mayTick, busy, currentUser, directory, request, act }: Props) {
  const templates = useApiQuery<ServiceTemplate[]>(mayChoose ? "/workshop/service-templates" : null).data ?? NONE;
  const template = detail.template ?? null;
  const checks = detail.checks ?? [];
  const choices = mayChoose && (templates.length > 0 || template !== null);
  if (!choices && !template && checks.length === 0) return null;
  const done = checks.filter((check) => check.done_at).length;
  return (
    <section className="job-card">
      <h2>{template ? template.name : "Servicemall"}</h2>
      {checks.length > 0 && (
        <>
          <p className="job-note">
            {done} av {checks.length} kontrollpunkter är klara.
          </p>
          <ul className="check-points">
            {checks.map((check) => (
              <li key={check.id}>
                <label className="job-check">
                  <input
                    type="checkbox"
                    checked={check.done_at !== null}
                    disabled={!mayTick || busy}
                    onChange={(event) =>
                      void act(
                        () => request(`${jobPath}/checks/${check.id}`, { method: "PATCH", body: JSON.stringify({ done: event.target.checked }) }),
                        "Kunde inte spara kontrollpunkten.",
                      )
                    }
                  />
                  <span>
                    {check.text}
                    {check.done_at && (
                      <small className="job-muted">
                        {" "}
                        {check.done_by ? `${userLabel(check.done_by, currentUser, directory)}, ` : ""}
                        {formatDateTime(check.done_at)}
                      </small>
                    )}
                  </span>
                </label>
              </li>
            ))}
          </ul>
        </>
      )}
      {choices && (
        <label className="job-field">
          <span>Mall för jobbet</span>
          <select
            value={template?.id ?? ""}
            disabled={busy}
            onChange={(event) =>
              void act(
                () => request(`${jobPath}/template`, { method: "PUT", body: JSON.stringify({ template_id: event.target.value || null }) }),
                "Kunde inte byta mall.",
                event.target.value ? "Mallens material är planerat på ordern." : "Mallen är borttagen från ordern. Planerat material är kvar.",
              )
            }
          >
            <option value="">Ingen mall</option>
            {template && !templates.some((each) => each.id === template.id) && <option value={template.id}>{template.name}</option>}
            {templates.map((each) => (
              <option key={each.id} value={each.id}>
                {each.name}
              </option>
            ))}
          </select>
        </label>
      )}
    </section>
  );
}

export default JobTemplateCard;
