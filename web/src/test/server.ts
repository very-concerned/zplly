import { http, HttpResponse } from "msw";
import { setupServer } from "msw/node";

import type { AuthIdentityResponse } from "../api/generated/types.gen";

export const testIdentity: AuthIdentityResponse = {
  name: "admin",
  scopes: ["admin"],
};

export const apiUrl = (path: string): string => `${window.location.origin}${path}`;

export function authMeSuccess(
  identity: AuthIdentityResponse = testIdentity,
): ReturnType<typeof http.get> {
  return http.get(apiUrl("/api/v1/auth/me"), () => HttpResponse.json(identity));
}

export function authMeUnauthorized(): ReturnType<typeof http.get> {
  return http.get(apiUrl("/api/v1/auth/me"), () =>
    HttpResponse.json(
      { error: { code: "unauthorized", message: "missing or invalid API key" } },
      { status: 401 },
    ),
  );
}

export const server = setupServer();
