import { createClient, createConfig } from "./generated/client";
import {
  authMe,
  calibratePrinter as calibratePrinterRequest,
  cancelJob as cancelJobRequest,
  createTemplate as createTemplateRequest,
  deleteTemplate as deleteTemplateRequest,
  getJob as getJobRequest,
  getTemplate as getTemplateRequest,
  listJobs as listJobsRequest,
  listPrinters as listPrintersRequest,
  listTemplates as listTemplatesRequest,
  submitBatch as submitBatchRequest,
  submitPrint as submitPrintRequest,
  testPrint as testPrintRequest,
  updateTemplate as updateTemplateRequest,
} from "./generated/sdk.gen";
import type {
  AuthIdentityResponse,
  BatchPrintRequest,
  CalibrationResponse,
  JobResponse,
  ListJobsData,
  PrinterResponse,
  PrintRequest,
  TemplateCreateRequest,
  TemplateDetail,
  TemplateSummary,
  TemplateUpdateRequest,
} from "./generated/types.gen";
import { toApiError } from "./errors";

export type JobListQuery = NonNullable<ListJobsData["query"]>;

export interface ApiClientOptions {
  readonly getApiKey: () => string | null;
  readonly onUnauthorized: () => void;
}

export interface ApiClient {
  readonly authMe: () => Promise<AuthIdentityResponse>;
  readonly listPrinters: () => Promise<PrinterResponse[]>;
  readonly calibratePrinter: (printerId: string) => Promise<CalibrationResponse>;
  readonly testPrint: (printerId: string) => Promise<JobResponse>;
  readonly listJobs: (query?: JobListQuery) => Promise<JobResponse[]>;
  readonly getJob: (jobId: string) => Promise<JobResponse>;
  readonly cancelJob: (jobId: string) => Promise<JobResponse>;
  readonly submitPrint: (body: PrintRequest) => Promise<JobResponse>;
  readonly submitBatch: (body: BatchPrintRequest) => Promise<JobResponse>;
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
    listPrinters: async (): Promise<PrinterResponse[]> => {
      const result = await listPrintersRequest({ client });
      if (result.data !== undefined) {
        return result.data;
      }
      throw toApiError(result.error, result.response);
    },
    calibratePrinter: async (printerId: string): Promise<CalibrationResponse> => {
      const result = await calibratePrinterRequest({
        client,
        path: { printer_id: printerId },
      });
      if (result.data !== undefined) {
        return result.data;
      }
      throw toApiError(result.error, result.response);
    },
    testPrint: async (printerId: string): Promise<JobResponse> => {
      const result = await testPrintRequest({
        client,
        path: { printer_id: printerId },
      });
      if (result.data !== undefined) {
        return result.data;
      }
      throw toApiError(result.error, result.response);
    },
    listJobs: async (query?: JobListQuery): Promise<JobResponse[]> => {
      const result = await listJobsRequest({ client, query: query ?? {} });
      if (result.data !== undefined) {
        return result.data;
      }
      throw toApiError(result.error, result.response);
    },
    getJob: async (jobId: string): Promise<JobResponse> => {
      const result = await getJobRequest({ client, path: { job_id: jobId } });
      if (result.data !== undefined) {
        return result.data;
      }
      throw toApiError(result.error, result.response);
    },
    cancelJob: async (jobId: string): Promise<JobResponse> => {
      const result = await cancelJobRequest({ client, path: { job_id: jobId } });
      if (result.data !== undefined) {
        return result.data;
      }
      throw toApiError(result.error, result.response);
    },
    submitPrint: async (body: PrintRequest): Promise<JobResponse> => {
      const result = await submitPrintRequest({ client, body });
      if (result.data !== undefined) {
        return result.data;
      }
      throw toApiError(result.error, result.response);
    },
    submitBatch: async (body: BatchPrintRequest): Promise<JobResponse> => {
      const result = await submitBatchRequest({ client, body });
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
