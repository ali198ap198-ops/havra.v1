import { Link } from "react-router";
import { PATHS, setupPath, setupSections, type SetupSection } from "../app/navigation";
import type { UserRole } from "../shared/roles";
import type { ApiRequest } from "../shared/types";
import ExportTab from "./ExportTab";
import FortnoxTab from "./FortnoxTab";
import HistoryTab from "./HistoryTab";
import SetupImportPage from "./SetupImportPage";
import SystemsTab from "./SystemsTab";
import "./setup.css";

type Props = { apiRequest: ApiRequest; role: UserRole; section: SetupSection };

const LABELS: Record<SetupSection, string> = {
  file: "Läs in fil",
  systems: "System",
  fortnox: "Fortnox",
  history: "Historik",
  export: "Export",
};

/** Import och integrationer: everything that goes in and out of the app. */
function ImportCentre({ apiRequest, role, section }: Props) {
  const sections = setupSections(role);
  return (
    <div className="page setup-page">
      <h1>Import och integrationer</h1>
      <nav className="segmented page-tabs" aria-label="Import och integrationer">
        {sections.map((each) => (
          <Link key={each} to={setupPath(each)} className={each === section ? "selected" : ""} aria-current={each === section ? "page" : undefined}>
            {LABELS[each]}
          </Link>
        ))}
        {sections.includes("fortnox") && <Link to={PATHS.pyramid}>Pyramid</Link>}
      </nav>
      {section === "file" && <SetupImportPage apiRequest={apiRequest} role={role} />}
      {section === "systems" && <SystemsTab role={role} />}
      {section === "fortnox" && <FortnoxTab role={role} />}
      {section === "history" && <HistoryTab />}
      {section === "export" && <ExportTab role={role} />}
    </div>
  );
}

export default ImportCentre;
