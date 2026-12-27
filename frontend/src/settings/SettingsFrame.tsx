import { useEffect, useState, type ReactNode } from "react";
import { Link, useLocation } from "react-router";
import { ArrowLeft } from "lucide-react";
import { SETTINGS_IDS, settingsPath, type SettingsGroup } from "../app/navigation";
import { GROUP_TITLES } from "./groups";
import "./settings.css";

/** The group being read: the last one whose heading has passed the upper
 * part of the window, or at the very end the last one. */
function groupInView(groups: SettingsGroup[]): SettingsGroup | undefined {
  const root = document.documentElement;
  if (window.scrollY > 0 && window.scrollY + window.innerHeight >= root.scrollHeight - 2) return groups.at(-1);
  const passed = groups.filter((group) => (document.getElementById(SETTINGS_IDS[group])?.getBoundingClientRect().top ?? Infinity) < window.innerHeight / 4);
  return passed.at(-1) ?? groups[0];
}

/** Follows the scrolling. A group chosen in the list stays marked until the
 * user scrolls: near the end of the page it cannot reach the top. */
function useGroupInView(groups: SettingsGroup[], chosen: SettingsGroup | null, following: boolean): SettingsGroup | null {
  const [scrolledTo, setScrolledTo] = useState<{ from: SettingsGroup | null; group: SettingsGroup | undefined } | null>(null);
  useEffect(() => {
    if (!following) return;
    const gestures = ["wheel", "touchmove", "keydown", "pointerdown"] as const;
    let byUser = false;
    const mark = () => (byUser = true);
    const follow = () => {
      if (byUser) setScrolledTo({ from: chosen, group: groupInView(groups) });
    };
    for (const gesture of gestures) window.addEventListener(gesture, mark, { passive: true });
    window.addEventListener("scroll", follow, { passive: true });
    return () => {
      for (const gesture of gestures) window.removeEventListener(gesture, mark);
      window.removeEventListener("scroll", follow);
    };
  }, [groups, chosen, following]);
  return (scrolledTo?.from === chosen && scrolledTo.group) || chosen;
}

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

  const current = useGroupInView(groups, open, !title);

  return (
    <div className="settings">
      <nav className="settings-nav" aria-label="Inställningar">
        {groups.map((group) => (
          <Link key={group} to={settingsPath(group)} aria-current={group === current ? "true" : undefined}>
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
