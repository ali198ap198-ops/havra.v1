import { Link } from "react-router";
import { SETTINGS_PATHS, type SettingsSection } from "../app/navigation";
import CompanyPage from "../office/CompanyPage";
import { can } from "../shared/roles";
import type { ApiRequest, AppUser } from "../shared/types";
import AccountSettings from "./AccountSettings";
import SizeSettings from "./SizeSettings";

const LABELS: Record<SettingsSection, string> = { size: "Storlek", company: "Företaget", account: "Konto" };

type Props = {
  apiRequest: ApiRequest;
  currentUser: AppUser;
  // The tabs this user has, and the open one (navigation.ts, settingsFor).
  sections: SettingsSection[];
  section: SettingsSection;
};

function SettingsPage({ apiRequest, currentUser, sections, section }: Props) {
  return (
    <div className="job-page settings-page">
      <div className="office-head">
        <div className="job-row spread">
          <h1>Inställningar</h1>
        </div>
        {sections.length > 1 && (
          <nav className="segmented page-tabs" aria-label="Inställningar">
            {sections.map((each) => (
              <Link key={each} to={SETTINGS_PATHS[each]} aria-current={each === section ? "page" : undefined}>
                {LABELS[each]}
              </Link>
            ))}
          </nav>
        )}
      </div>
      {section === "account" ? (
        <AccountSettings email={currentUser.email} />
      ) : section === "company" ? (
        <CompanyPage apiRequest={apiRequest} currentUser={currentUser} canEdit={can(currentUser.role, "invoice")} />
      ) : (
        <SizeSettings />
      )}
    </div>
  );
}

export default SettingsPage;
