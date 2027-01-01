import type { ReactElement, ReactNode } from "react";

import { useAuth } from "../auth/authContext";

interface RequireAdminProps {
  readonly children: ReactNode;
}

export function RequireAdmin({ children }: RequireAdminProps): ReactElement {
  const { identity } = useAuth();
  const isAdmin = identity?.scopes.includes("admin") ?? false;
  if (!isAdmin) {
    return (
      <section className="page">
        <div className="panel access-denied">
          <p className="eyebrow">Permission required</p>
          <h1>Admin scope required</h1>
          <p className="muted">
            This action needs an API key with the <code>admin</code> scope. Forget this key and
            connect with an admin key to create or edit templates.
          </p>
        </div>
      </section>
    );
  }
  return <>{children}</>;
}
