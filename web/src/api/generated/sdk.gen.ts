// @ts-nocheck

import type { Client, ClientMeta, Options as Options2, RequestResult, TDataShape } from './client';
import { client } from './client.gen';
import type { AuthMeData, AuthMeErrors, AuthMeResponses, CalibratePrinterData, CalibratePrinterErrors, CalibratePrinterResponses, CancelJobData, CancelJobErrors, CancelJobResponses, CreateTemplateData, CreateTemplateErrors, CreateTemplateResponses, DeleteTemplateData, DeleteTemplateErrors, DeleteTemplateResponses, GetJobData, GetJobErrors, GetJobResponses, GetPrinterData, GetPrinterErrors, GetPrinterResponses, GetTemplateData, GetTemplateErrors, GetTemplateResponses, HealthzData, HealthzErrors, HealthzResponses, ListJobsData, ListJobsErrors, ListJobsResponses, ListPrintersData, ListPrintersErrors, ListPrintersResponses, ListTemplatesData, ListTemplatesErrors, ListTemplatesResponses, SubmitBatchData, SubmitBatchErrors, SubmitBatchResponses, SubmitPrintData, SubmitPrintErrors, SubmitPrintResponses, TestPrintData, TestPrintErrors, TestPrintResponses, UpdateTemplateData, UpdateTemplateErrors, UpdateTemplateResponses } from './types.gen';

export type Options<TData extends TDataShape = TDataShape, ThrowOnError extends boolean = boolean, TResponse = unknown> = Options2<TData, ThrowOnError, TResponse> & {
    /**
     * You can provide a client instance returned by `createClient()` instead of
     * individual options. This might be also useful if you want to implement a
     * custom client.
     */
    client?: Client;
    /**
     * You can pass arbitrary values through the `meta` object. This can be
     * used to access values that aren't defined as part of the SDK function.
     */
    meta?: keyof ClientMeta extends never ? Record<string, unknown> : ClientMeta;
};

/**
 * Auth Me
 */
export const authMe = <ThrowOnError extends boolean = false>(options?: Options<AuthMeData, ThrowOnError>): RequestResult<AuthMeResponses, AuthMeErrors, ThrowOnError> => (options?.client ?? client).get<AuthMeResponses, AuthMeErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/auth/me',
    ...options
});

/**
 * List Jobs
 */
export const listJobs = <ThrowOnError extends boolean = false>(options?: Options<ListJobsData, ThrowOnError>): RequestResult<ListJobsResponses, ListJobsErrors, ThrowOnError> => (options?.client ?? client).get<ListJobsResponses, ListJobsErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/jobs',
    ...options
});

/**
 * Cancel Job
 */
export const cancelJob = <ThrowOnError extends boolean = false>(options: Options<CancelJobData, ThrowOnError>): RequestResult<CancelJobResponses, CancelJobErrors, ThrowOnError> => (options.client ?? client).delete<CancelJobResponses, CancelJobErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/jobs/{job_id}',
    ...options
});

/**
 * Get Job
 */
export const getJob = <ThrowOnError extends boolean = false>(options: Options<GetJobData, ThrowOnError>): RequestResult<GetJobResponses, GetJobErrors, ThrowOnError> => (options.client ?? client).get<GetJobResponses, GetJobErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/jobs/{job_id}',
    ...options
});

/**
 * Submit Print
 */
export const submitPrint = <ThrowOnError extends boolean = false>(options: Options<SubmitPrintData, ThrowOnError>): RequestResult<SubmitPrintResponses, SubmitPrintErrors, ThrowOnError> => (options.client ?? client).post<SubmitPrintResponses, SubmitPrintErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/print',
    ...options,
    headers: {
        'Content-Type': 'application/json',
        ...options.headers
    }
});

/**
 * Submit Batch
 */
export const submitBatch = <ThrowOnError extends boolean = false>(options: Options<SubmitBatchData, ThrowOnError>): RequestResult<SubmitBatchResponses, SubmitBatchErrors, ThrowOnError> => (options.client ?? client).post<SubmitBatchResponses, SubmitBatchErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/print/batch',
    ...options,
    headers: {
        'Content-Type': 'application/json',
        ...options.headers
    }
});

/**
 * List Printers
 */
export const listPrinters = <ThrowOnError extends boolean = false>(options?: Options<ListPrintersData, ThrowOnError>): RequestResult<ListPrintersResponses, ListPrintersErrors, ThrowOnError> => (options?.client ?? client).get<ListPrintersResponses, ListPrintersErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/printers',
    ...options
});

/**
 * Get Printer
 */
export const getPrinter = <ThrowOnError extends boolean = false>(options: Options<GetPrinterData, ThrowOnError>): RequestResult<GetPrinterResponses, GetPrinterErrors, ThrowOnError> => (options.client ?? client).get<GetPrinterResponses, GetPrinterErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/printers/{printer_id}',
    ...options
});

/**
 * Calibrate Printer
 */
export const calibratePrinter = <ThrowOnError extends boolean = false>(options: Options<CalibratePrinterData, ThrowOnError>): RequestResult<CalibratePrinterResponses, CalibratePrinterErrors, ThrowOnError> => (options.client ?? client).post<CalibratePrinterResponses, CalibratePrinterErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/printers/{printer_id}/calibrate',
    ...options
});

/**
 * Test Print
 */
export const testPrint = <ThrowOnError extends boolean = false>(options: Options<TestPrintData, ThrowOnError>): RequestResult<TestPrintResponses, TestPrintErrors, ThrowOnError> => (options.client ?? client).post<TestPrintResponses, TestPrintErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/printers/{printer_id}/test-print',
    ...options
});

/**
 * List Templates
 */
export const listTemplates = <ThrowOnError extends boolean = false>(options?: Options<ListTemplatesData, ThrowOnError>): RequestResult<ListTemplatesResponses, ListTemplatesErrors, ThrowOnError> => (options?.client ?? client).get<ListTemplatesResponses, ListTemplatesErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/templates',
    ...options
});

/**
 * Create Template
 */
export const createTemplate = <ThrowOnError extends boolean = false>(options: Options<CreateTemplateData, ThrowOnError>): RequestResult<CreateTemplateResponses, CreateTemplateErrors, ThrowOnError> => (options.client ?? client).post<CreateTemplateResponses, CreateTemplateErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/templates',
    ...options,
    headers: {
        'Content-Type': 'application/json',
        ...options.headers
    }
});

/**
 * Delete Template
 */
export const deleteTemplate = <ThrowOnError extends boolean = false>(options: Options<DeleteTemplateData, ThrowOnError>): RequestResult<DeleteTemplateResponses, DeleteTemplateErrors, ThrowOnError> => (options.client ?? client).delete<DeleteTemplateResponses, DeleteTemplateErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/templates/{template_id}',
    ...options
});

/**
 * Get Template
 */
export const getTemplate = <ThrowOnError extends boolean = false>(options: Options<GetTemplateData, ThrowOnError>): RequestResult<GetTemplateResponses, GetTemplateErrors, ThrowOnError> => (options.client ?? client).get<GetTemplateResponses, GetTemplateErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/templates/{template_id}',
    ...options
});

/**
 * Update Template
 */
export const updateTemplate = <ThrowOnError extends boolean = false>(options: Options<UpdateTemplateData, ThrowOnError>): RequestResult<UpdateTemplateResponses, UpdateTemplateErrors, ThrowOnError> => (options.client ?? client).put<UpdateTemplateResponses, UpdateTemplateErrors, ThrowOnError>({
    security: [{ scheme: 'bearer', type: 'http' }],
    url: '/api/v1/templates/{template_id}',
    ...options,
    headers: {
        'Content-Type': 'application/json',
        ...options.headers
    }
});

/**
 * Healthz
 */
export const healthz = <ThrowOnError extends boolean = false>(options?: Options<HealthzData, ThrowOnError>): RequestResult<HealthzResponses, HealthzErrors, ThrowOnError> => (options?.client ?? client).get<HealthzResponses, HealthzErrors, ThrowOnError>({ url: '/healthz', ...options });
