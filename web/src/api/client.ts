import { createClient, createConfig } from "./generated/client";
import { authMe } from "./generated/sdk.gen";
import type { AuthIdentityResponse } from "./generated/types.gen";
import { toApiError } from "./errors";

export interface ApiClientOptions {
  readonly getApiKey: () => string | null;
  readonly onUnauthorized: () => void;
}

export interface ApiClient {
  readonly authMe: () => Promise<AuthIdentityResponse>;
}

export function createApiClient(options: ApiClientOptions): ApiClient {
  const baseUrl = typeof window === "undefined" ? "" : window.location.origin;
  const client = createClient(
    createConfig({
      baseUrl,
      auth: () => options.getApiKey() ?? undefined,
    }),
  );
  client.interceptors.response.use((response) => {
    if (response.status === 401) {
      options.onUnauthorized();
    }
    return response;
  });

  return {
    authMe: async (): Promise<AuthIdentityResponse> => {
      const result = await authMe({ client });
      if (result.data !== undefined) {
        return result.data;
      }
      throw toApiError(result.error, result.response);
    },
  };
}
