import { useLayoutEffect, useRef, type ReactNode } from "react";

type Props = { className?: string; children: ReactNode };

/** Copies each column's heading to its cells, so that a phone can show a
 * row as a card with the heading beside every value (warehouse.css). */
function labelCells(table: HTMLTableElement) {
  const headings = [...table.querySelectorAll(":scope > thead th")].map((cell) => cell.textContent?.trim() ?? "");
  for (const row of table.querySelectorAll<HTMLTableRowElement>(":scope > tbody > tr")) {
    let column = 0;
    for (const cell of row.cells) {
      const label = cell.colSpan > 1 ? "" : (headings[column] ?? "");
      if (cell.dataset.label !== label) cell.dataset.label = label;
      column += cell.colSpan;
    }
  }
}

/** A table that turns into one card per row on a phone. The roles are
 * written out because the cards' CSS would otherwise take them away from
 * a screen reader. */
function DataTable({ className = "data-table", children }: Props) {
  const ref = useRef<HTMLTableElement>(null);
  useLayoutEffect(() => {
    const table = ref.current;
    if (!table) return;
    labelCells(table);
    // Rows are added and opened without this component rendering again.
    const observer = new MutationObserver(() => labelCells(table));
    observer.observe(table, { childList: true, subtree: true });
    return () => observer.disconnect();
  }, []);
  return (
    <table ref={ref} className={className} role="table">
      {children}
    </table>
  );
}

export default DataTable;
