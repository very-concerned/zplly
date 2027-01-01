import type { ReactElement } from "react";
import { NavLink, Outlet } from "react-router";

import { useAuth } from "../auth/authContext";

const NAV_ITEMS: readonly { readonly to: string; readonly label: string }[] = [
  { to: "/printers", label: "Printers" },
  { to: "/templates", label: "Templates" },
  { to: "/jobs", label: "Jobs" },
  { to: "/print", label: "Print" },
];

export function AppShell(): ReactElement {
  const { identity, signOut } = useAuth();
  const scopes = identity?.scopes.join(", ") ?? "";

  return (
    <div className="app-shell">
      <header className="app-header">
        <div className="brand">
          <span className="brand-mark" aria-hidden="true">
            ▤
          </span>
          <span>zplly</span>
        </div>
        <nav className="app-nav" aria-label="Main navigation">
          {NAV_ITEMS.map((item) => (
            <NavLink
              key={item.to}
              to={item.to}
              className={({ isActive }) => (isActive ? "nav-link active" : "nav-link")}
            >
              {item.label}
            </NavLink>
          ))}
        </nav>
        <div className="auth-summary">
          <span className="key-name" title="API key used for this session">
            {identity?.name ?? "Unknown key"}
          </span>
          <span className="scope-badge">{scopes}</span>
          <button
            type="button"
            className="secondary-button"
            onClick={() => {
              signOut();
            }}
          >
            Forget key
          </button>
        </div>
      </header>
      <main className="app-main">
        <Outlet />
      </main>
    </div>
  );
}
