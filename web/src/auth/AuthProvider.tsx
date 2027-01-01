import { useQueryClient } from "@tanstack/react-query";
import type { ReactElement, ReactNode } from "react";
import { useCallback, useEffect, useMemo, useState } from "react";

import { createApiClient } from "../api/client";
import { ApiError } from "../api/errors";
import { AuthContext } from "./authContext";
import type { AuthContextValue, AuthIdentity, AuthStatus } from "./authContext";
import { clearStoredApiKey, loadStoredApiKey, SessionKeyStore, storeApiKey } from "./authStorage";

interface AuthProviderProps {
  readonly children: ReactNode;
}

function messageForError(error: unknown): string {
  if (error instanceof ApiError) {
    return error.message;
  }
  return "Unable to verify the API key.";
}

export function AuthProvider({ children }: AuthProviderProps): ReactElement {
  const queryClient = useQueryClient();
  const [initialKey] = useState<string | null>(() => loadStoredApiKey());
  const [keyStore] = useState<SessionKeyStore>(() => new SessionKeyStore(initialKey));
  const [status, setStatus] = useState<AuthStatus>(
    initialKey === null ? "unauthenticated" : "checking",
  );
  const [identity, setIdentity] = useState<AuthIdentity | null>(null);
  const [startupError, setStartupError] = useState<string | null>(null);

  const handleUnauthorized = useCallback((): void => {
    keyStore.set(null);
    clearStoredApiKey();
    setIdentity(null);
    setStartupError("Your API key was rejected. Enter a valid key to continue.");
    setStatus("unauthenticated");
    queryClient.clear();
  }, [keyStore, queryClient]);

  const apiClient = useMemo(
    () =>
      createApiClient({
        getApiKey: () => keyStore.get(),
        onUnauthorized: handleUnauthorized,
      }),
    [keyStore, handleUnauthorized],
  );

  useEffect(() => {
    if (status !== "checking") {
      return;
    }
    let cancelled = false;
    const verifyStoredKey = async (): Promise<void> => {
      try {
        const verified = await apiClient.authMe();
        if (!cancelled) {
          setIdentity(verified);
          setStartupError(null);
          setStatus("authenticated");
        }
      } catch (error) {
        if (cancelled) {
          return;
        }
        if (error instanceof ApiError && error.status === 401) {
          // The response interceptor already cleared the rejected key and cache.
          return;
        }
        keyStore.set(null);
        setStartupError(messageForError(error));
        setStatus("unauthenticated");
      }
    };
    void verifyStoredKey();
    return () => {
      cancelled = true;
    };
  }, [apiClient, keyStore, status]);

  const signIn = useCallback(
    async (apiKey: string, remember: boolean): Promise<void> => {
      const trimmed = apiKey.trim();
      keyStore.set(trimmed);
      setStartupError(null);
      try {
        const verified = await apiClient.authMe();
        if (remember) {
          storeApiKey(trimmed);
        } else {
          clearStoredApiKey();
        }
        setIdentity(verified);
        setStatus("authenticated");
        queryClient.clear();
      } catch (error) {
        keyStore.set(null);
        clearStoredApiKey();
        setIdentity(null);
        setStatus("unauthenticated");
        queryClient.clear();
        throw error;
      }
    },
    [apiClient, keyStore, queryClient],
  );

  const signOut = useCallback((): void => {
    keyStore.set(null);
    clearStoredApiKey();
    setIdentity(null);
    setStartupError(null);
    setStatus("unauthenticated");
    queryClient.clear();
  }, [keyStore, queryClient]);

  const value = useMemo<AuthContextValue>(
    () => ({ api: apiClient, status, identity, startupError, signIn, signOut }),
    [apiClient, status, identity, startupError, signIn, signOut],
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}
