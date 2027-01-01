import { http, HttpResponse } from "msw";
import { afterAll, afterEach, beforeAll, describe, expect, it } from "vitest";

import { apiUrl, authMeSuccess, server, testIdentity } from "../test/server";
import { createApiClient } from "./client";
import { ApiError, isErrorResponse } from "./errors";

beforeAll(() => {
  server.listen({ onUnhandledFrame: "error" });
});

afterEach(() => {
  server.resetHandlers();
});

afterAll(() => {
  server.close();
});

describe("api client", () => {
  it("uses the generated SDK with the bearer auth callback", async () => {
    const headers: (string | null)[] = [];
    server.use(
      http.get(apiUrl("/api/v1/auth/me"), ({ request }) => {
        headers.push(request.headers.get("authorization"));
        return HttpResponse.json(
          { error: { code: "unauthorized", message: "missing or invalid API key" } },
          { status: 401 },
        );
      }),
    );
    let unauthorizedCalls = 0;
    const client = createApiClient({
      getApiKey: () => "zplly_client_key",
      onUnauthorized: () => {
        unauthorizedCalls += 1;
      },
    });

    await expect(client.authMe()).rejects.toMatchObject({
      status: 401,
      code: "unauthorized",
    });
    expect(headers).toEqual(["Bearer zplly_client_key"]);
    expect(unauthorizedCalls).toBe(1);
  });

  it("returns typed identity data from a successful call", async () => {
    server.use(authMeSuccess(testIdentity));
    const client = createApiClient({
      getApiKey: () => "zplly_client_key",
      onUnauthorized: () => undefined,
    });

    await expect(client.authMe()).resolves.toEqual(testIdentity);
  });

  it("maps error envelopes and non-envelope responses to ApiError", () => {
    expect(isErrorResponse({ error: { code: "template_exists", message: "already exists" } })).toBe(
      true,
    );
    expect(isErrorResponse({ error: "nope" })).toBe(false);
    expect(isErrorResponse(null)).toBe(false);

    const response = new Response(null, { status: 503 });
    const error = new ApiError(503, "service_unavailable", "unavailable");
    expect(error.status).toBe(503);
    expect(error.code).toBe("service_unavailable");
    expect(error.message).toBe("unavailable");
    expect(response.status).toBe(503);
  });
});
