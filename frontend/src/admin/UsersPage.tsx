import { useState } from "react";
import { UserPlus } from "lucide-react";
import { useApiQuery } from "../api/query";
import { roleLabel } from "../shared/roles";
import type { AppUser, StockLocation } from "../shared/types";
import NewUserForm from "./NewUserForm";
import UserItem from "./UserItem";
import { isLastAdmin, listedUsers, userErrorText, vanOf, type UserFilter } from "./users";
import "./users.css";

// A search field is only in the way in a short list.
const SEARCH_FROM = 8;

// "Användare": a customer administrator's own company, or every tenant for
// a platform administrator.
function UsersPage({ currentUser }: { currentUser: AppUser }) {
  const query = useApiQuery<AppUser[]>("/users");
  // Whose van is whose. A platform administrator has no workshop data.
  const locations = useApiQuery<StockLocation[]>(currentUser.role === "platform_admin" ? null : "/workshop/locations").data ?? [];
  const [adding, setAdding] = useState(false);
  const [filter, setFilter] = useState<UserFilter>("active");
  const [search, setSearch] = useState("");
  const [notice, setNotice] = useState("");

  const users = query.data ?? [];
  const active = users.filter((user) => user.is_active).length;
  const inactive = users.length - active;
  const shown = listedUsers(users, filter, search, roleLabel);

  const done = (message: string) => {
    setNotice(message);
    setAdding(false);
  };

  return (
    <div className="page users-page">
      <div className="page-heading">
        <div>
          <h1>Användare</h1>
          <p>Vilka som kan logga in, och vad var och en får göra.</p>
        </div>
        {!adding && (
          <button
            type="button"
            className="button primary"
            onClick={() => {
              setNotice("");
              setAdding(true);
            }}
          >
            <UserPlus size={18} aria-hidden="true" /> Lägg till
          </button>
        )}
      </div>

      {notice && (
        <p className="notice success" role="status">
          {notice}
        </p>
      )}
      {query.error !== null && (
        <div className="notice error" role="alert">
          {userErrorText(query.error, "Kunde inte hämta användarna.")}{" "}
          <button type="button" className="button secondary small" onClick={query.reload}>
            Försök igen
          </button>
        </div>
      )}

      {adding && <NewUserForm currentUser={currentUser} users={users} onDone={done} onCancel={() => setAdding(false)} />}

      {query.loading ? (
        <p className="muted">Hämtar användare...</p>
      ) : (
        query.data && (
          <>
            <div className="users-toolbar">
              <div className="segmented" role="group" aria-label="Visa">
                <button type="button" aria-pressed={filter === "active"} onClick={() => setFilter("active")}>
                  Aktiva ({active})
                </button>
                <button type="button" aria-pressed={filter === "inactive"} onClick={() => setFilter("inactive")}>
                  Inaktiverade ({inactive})
                </button>
              </div>
              {users.length >= SEARCH_FROM && (
                <input type="search" aria-label="Sök användare" placeholder="Sök namn, e-post eller roll" value={search} onChange={(event) => setSearch(event.target.value)} />
              )}
            </div>
            {shown.length === 0 ? (
              <div className="card users-empty">
                {search.trim() ? (
                  <>
                    <strong>Ingen träff på ”{search.trim()}”</strong>
                    <p className="muted">Prova en del av namnet, eller titta bland {filter === "active" ? "inaktiverade" : "aktiva"}.</p>
                  </>
                ) : filter === "inactive" ? (
                  <>
                    <strong>Ingen är inaktiverad</strong>
                    <p className="muted">När någon slutar inaktiverar du kontot. Då hamnar det här, och allt personen har gjort finns kvar.</p>
                  </>
                ) : (
                  <>
                    <strong>Inga aktiva användare</strong>
                    <p className="muted">Tryck på Lägg till för att ge någon ett konto.</p>
                  </>
                )}
              </div>
            ) : (
              <ul className="card user-list">
                {shown.map((user) => (
                  <UserItem key={user.id} user={user} currentUser={currentUser} lastAdmin={isLastAdmin(user, users)} van={vanOf(user, locations)} onDone={done} />
                ))}
              </ul>
            )}
            {filter === "active" && users.length === 1 && users[0]?.id === currentUser.id && !adding && (
              <p className="muted">Än så länge är det bara du. Lägg till kontor, lager och tekniker, så får var och en sina egna sidor.</p>
            )}
          </>
        )
      )}
    </div>
  );
}

export default UsersPage;
