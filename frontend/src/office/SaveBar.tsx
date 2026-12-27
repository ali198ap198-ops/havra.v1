type Props = {
  changed: boolean;
  busy: boolean;
  error: string;
  notice: string;
  // Something on the page cannot be saved as it is.
  blocked?: boolean;
};

/** A form's one Spara, with what has happened. It follows along at the
 * bottom of the screen while there are changes. */
function SaveBar({ changed, busy, error, notice, blocked = false }: Props) {
  return (
    <div className={`save-bar${changed || busy ? " floating" : ""}`}>
      <span className="save-bar-status" role="status">
        {error ? (
          <span className="job-error-text">{error}</span>
        ) : notice ? (
          <span className="job-ok-text">{notice}</span>
        ) : changed ? (
          "Du har ändringar som inte är sparade."
        ) : (
          "Allt är sparat."
        )}
      </span>
      <button type="submit" className="button primary" disabled={busy || !changed || blocked}>
        {busy ? "Sparar..." : "Spara"}
      </button>
    </div>
  );
}

export default SaveBar;
