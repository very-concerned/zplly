import { createContext, useContext } from "react";

import type { ApiClient } from "../api/client";
import type { AuthIdentityResponse } from "../api/generated/types.gen";

export type AuthStatus = "checking" | "unauthenticated" | "authenticated";
export type AuthIdentity = AuthIdentityResponse;

export interface AuthContextValue {
  readonly status: AuthStatus;
  readonly identity: AuthIdentity | null;
  readonly api: ApiClient;
  readonly startupError: string | null;
  readonly signIn: (apiKey: string, remember: boolean) => Promise<void>;
  readonly signOut: () => void;
}

export const AuthContext = createContext<AuthContextValue | null>(null);

export function useAuth(): AuthContextValue {
  const context = useContext(AuthContext);
  if (context === null) {
    throw new Error("useAuth must be used within an AuthProvider");
  }
  return context;
}
