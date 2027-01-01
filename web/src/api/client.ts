import { createClient, createConfig } from "./generated/client";
import {
  authMe,
  createTemplate as createTemplateRequest,
  deleteTemplate as deleteTemplateRequest,
  getTemplate as getTemplateRequest,
  listTemplates as listTemplatesRequest,
  updateTemplate as updateTemplateRequest,
} from "./generated/sdk.gen";
import type {
  AuthIdentityResponse,
  TemplateCreateRequest,
  TemplateDetail,
  TemplateSummary,
  TemplateUpdateRequest,
} from "./generated/types.gen";
import { toApiError } from "./errors";

export interface ApiClientOptions {
  readonly getApiKey: () => string | null;
  readonly onUnauthorized: () => void;
}

export interface ApiClient {
  readonly authMe: () => Promise<AuthIdentityResponse>;
  readonly listTemplates: () => Promise<TemplateSummary[]>;
  readonly getTemplate: (templateId: string) => Promise<TemplateDetail>;
  readonly createTemplate: (body: TemplateCreateRequest) => Promise<TemplateDetail>;
  readonly updateTemplate: (
    templateId: string,
    body: TemplateUpdateRequest,
  ) => Promise<TemplateDetail>;
  readonly deleteTemplate: (templateId: string) => Promise<void>;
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
    listTemplates: async (): Promise<TemplateSummary[]> => {
      const result = await listTemplatesRequest({ client });
      if (result.data !== undefined) {
        return result.data;
      }
      throw toApiError(result.error, result.response);
    },
    getTemplate: async (templateId: string): Promise<TemplateDetail> => {
      const result = await getTemplateRequest({
        client,
        path: { template_id: templateId },
      });
      if (result.data !== undefined) {
        return result.data;
      }
      throw toApiError(result.error, result.response);
    },
    createTemplate: async (body: TemplateCreateRequest): Promise<TemplateDetail> => {
      const result = await createTemplateRequest({ client, body });
      if (result.data !== undefined) {
        return result.data;
      }
      throw toApiError(result.error, result.response);
    },
    updateTemplate: async (
      templateId: string,
      body: TemplateUpdateRequest,
    ): Promise<TemplateDetail> => {
      const result = await updateTemplateRequest({
        client,
        path: { template_id: templateId },
        body,
      });
      if (result.data !== undefined) {
        return result.data;
      }
      throw toApiError(result.error, result.response);
    },
    deleteTemplate: async (templateId: string): Promise<void> => {
      const result = await deleteTemplateRequest({
        client,
        path: { template_id: templateId },
      });
      if (result.response?.ok === true) {
        return;
      }
      throw toApiError(result.error, result.response);
    },
  };
}
