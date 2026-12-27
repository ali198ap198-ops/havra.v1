import { useState } from "react";
import { useApiClient } from "../api/query";
import { useOffline, useOfflineStore } from "../offline/OfflineContext";
import { InfoRow } from "./rows";

/** Whether the device has a connection, what waits to be sent, and a way
 * to empty what is kept for reading offline. Waiting changes are never
 * emptied. */
function OfflineRow() {
  const store = useOfflineStore();
  const client = useApiClient();
  const { online, entries } = useOffline();
  const [state, setState] = useState<"idle" | "busy" | "done" | "failed">("idle");
  if (!store) return null;

  async function empty() {
    if (!store) return;
    setState("busy");
    try {
      await store.clearKept();
      client.clear();
      setState("done");
    } catch {
      setState("failed");
    }
  }

  const waiting = entries.length === 0 ? "Allt är skickat." : `${entries.length === 1 ? "1 ändring" : `${entries.length} ändringar`} väntar på att skickas och ligger kvar.`;
  const kept =
    state === "done"
      ? "Tömt. Sidorna hämtas på nytt."
      : state === "failed"
        ? "Det gick inte att tömma. Försök igen."
        : online
          ? "Töm sparade sidor om något ser gammalt ut."
          : "Sparade sidor går att tömma när du har nät igen.";
  return (
    <InfoRow label={online ? "Ansluten" : "Offline"} hint={<span role="status">{`${waiting} ${kept}`}</span>}>
      <button type="button" className="button secondary" disabled={!online || state === "busy"} onClick={() => void empty()}>
        {state === "busy" ? "Tömmer..." : "Töm"}
      </button>
    </InfoRow>
  );
}

export default OfflineRow;
