import { controlRows, whollyDone, type StockControl } from "./setupImport";

/** The stock or register before and after, and what does not add up. */
function ControlTable({ control }: { control: StockControl }) {
  const rows = controlRows(control);
  return (
    <>
      <table className="table setup-control">
        <thead>
          <tr>
            <th scope="col">Kontroll</th>
            <th scope="col">Före</th>
            <th scope="col">Efter</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.name}>
              <th scope="row">{row.label}</th>
              <td>{row.before}</td>
              <td>
                {row.after}
                {row.difference && <strong className="setup-difference"> ({row.difference} oförklarat)</strong>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!whollyDone(control) && (
        <p className="job-error-text" role="alert">
          Importen är inte helt lyckad: det finns skillnader som filen inte förklarar. Någon kan ha arbetat i lagret samtidigt.
          Kolla Lagerhändelser, eller ångra importen i Historik.
        </p>
      )}
    </>
  );
}

export default ControlTable;
