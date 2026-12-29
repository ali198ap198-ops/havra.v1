import { useApiClient } from "../api/query";
import DownloadButton from "../shared/DownloadButton";
import { can, type UserRole } from "../shared/roles";
import { ENTITY_LABELS, SETUP_ENTITIES } from "./setupImport";

/** The company's own lists out again, to keep or take elsewhere. */
function ExportTab({ role }: { role: UserRole }) {
  const { request } = useApiClient();
  const allowed = SETUP_ENTITIES.filter((entity) => can(role, entity === "parts" ? "manage_parts" : "manage_registry"));
  return (
    <section className="job-card">
      <h2>Ta ut era uppgifter</h2>
      <p className="job-note">
        Listorna är er data som den är just nu. Rubrikerna är de som appen känner igen, så filen går att ändra i Excel och
        läsa in igen.
      </p>
      <ul className="setup-list">
        {allowed.map((entity) => (
          <li key={entity}>
            <strong>{ENTITY_LABELS[entity].title}</strong>
            <span className="setup-list-actions">
              {(["xlsx", "csv"] as const).map((format) => (
                <DownloadButton
                  key={format}
                  className="button secondary"
                  fileName={`${entity}.${format}`}
                  fetchFile={() => request(`/workshop/setup-import/export/${entity}.${format}`)}
                >
                  {format === "xlsx" ? "Excel" : "CSV"}
                </DownloadButton>
              ))}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}

export default ExportTab;
