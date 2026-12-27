import { useEffect, type ReactNode } from "react";
import { Link, useLocation } from "react-router";
import { ArrowLeft } from "lucide-react";
import { settingsPath, type SettingsGroup } from "../app/navigation";
import { GROUP_TITLES } from "./groups";
import "./settings.css";

type Props = {
  groups: SettingsGroup[];
  // The group being read, or the one an opened page belongs to.
  open: SettingsGroup | null;
  // A page opened from its group (the company, the prices): its name.
  title?: string;
  children: ReactNode;
};

/** Around every page of Inställningar: on a computer the list of groups to
 * the left, on a phone only the content, with a way back from an opened
 * page. */
function SettingsFrame({ groups, open, title, children }: Props) {
  // An opened page starts at its top, wherever the list was scrolled.
  const { pathname } = useLocation();
  useEffect(() => {
    if (title) window.scrollTo(0, 0);
  }, [title, pathname]);

  return (
    <div className="settings">
      <nav className="settings-nav" aria-label="Inställningar">
        {groups.map((group) => (
          <Link key={group} to={settingsPath(group)} aria-current={group === open ? "true" : undefined}>
            {GROUP_TITLES[group]}
          </Link>
        ))}
      </nav>
      <div className="settings-content">
        {title && open && (
          <Link className="button ghost back settings-back" to={settingsPath(open)}>
            <ArrowLeft size={18} aria-hidden="true" /> Inställningar
          </Link>
        )}
        <h1>{title ?? "Inställningar"}</h1>
        {children}
      </div>
    </div>
  );
}

export default SettingsFrame;
