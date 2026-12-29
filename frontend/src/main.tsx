import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./design/fonts.css";
import "./design/tokens.css";
import "./design/base.css";
import "./design/components.css";
import "./app/app.css";
import "./shared/jobs.css";
import "./warehouse/warehouse.css";
import "./warehouse/lager.css";
import "./warehouse/inventory.css";
import "./warehouse/parts.css";
import "./warehouse/flows.css";
import "./setup/setup.css";
import "./office/schedule.css";
import "./ai/ai.css";
import "./design/desktop.css";
import App from "./app/App.tsx";
import { applySize, readSize } from "./design/size.ts";
import { applyTheme, readTheme } from "./design/theme.ts";

// Before the first paint, so a dark choice never flashes light and the page
// never changes size.
applyTheme(readTheme());
applySize(readSize());

const root = document.getElementById("root");
if (!root) throw new Error("index.html has no #root element");

createRoot(root).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
