// @ts-nocheck

export type ClientOptions = {
    baseUrl: `${string}://openapi.json` | (string & {});
};

/**
 * AuthIdentityResponse
 */
export type AuthIdentityResponse = {
    /**
     * Name
     */
    name: string;
    /**
     * Scopes
     */
    scopes: Array<Scope>;
};

/**
 * BatchItemRequest
 */
export type BatchItemRequest = {
    /**
     * Data
     */
    data?: {
        [key: string]: string | number | number | boolean;
    };
    /**
     * Template
     */
    template: string;
};

/**
 * BatchPrintRequest
 *
 * Request body for submitting an ordered batch of labels.
 */
export type BatchPrintRequest = {
    /**
     * Cut
     */
    cut?: boolean;
    /**
     * Items
     */
    items: Array<BatchItemRequest>;
    /**
     * Printer
     */
    printer: string;
    /**
     * Reference
     */
    reference?: string | null;
};

/**
 * BlockedReason
 */
export type BlockedReason = 'printer_offline' | 'printer_error';

/**
 * CalibrationResponse
 */
export type CalibrationResponse = {
    /**
     * Bytes Written
     */
    bytes_written: number;
    /**
     * Message
     */
    message: string;
    /**
     * Printer
     */
    printer: string;
};

/**
 * ErrorDetail
 */
export type ErrorDetail = {
    /**
     * Code
     */
    code: string;
    /**
     * Message
     */
    message: string;
};

/**
 * ErrorResponse
 */
export type ErrorResponse = {
    error: ErrorDetail;
};

/**
 * HealthResponse
 */
export type HealthResponse = {
    /**
     * Status
     */
    status?: 'ok';
};

/**
 * JobKind
 */
export type JobKind = 'print' | 'batch';

/**
 * JobResponse
 */
export type JobResponse = {
    blocked_reason: BlockedReason | null;
    /**
     * Bytes Total
     */
    bytes_total: number;
    /**
     * Bytes Written
     */
    bytes_written: number | null;
    /**
     * Created At
     */
    created_at: string;
    error: ErrorDetail | null;
    /**
     * Finished At
     */
    finished_at: string | null;
    /**
     * Id
     */
    id: string;
    /**
     * Item Count
     */
    item_count: number;
    kind: JobKind;
    /**
     * Printer
     */
    printer: string;
    /**
     * Reference
     */
    reference: string | null;
    /**
     * Started At
     */
    started_at: string | null;
    status: JobStatus;
    /**
     * Template
     */
    template: string;
};

/**
 * JobStatus
 */
export type JobStatus = 'queued' | 'sending' | 'completed' | 'unknown' | 'failed' | 'cancelled';

/**
 * MediaResponse
 */
export type MediaResponse = {
    /**
     * Dpmm
     */
    dpmm: number;
    /**
     * Gap Mm
     */
    gap_mm: number | null;
    /**
     * Height Mm
     */
    height_mm: number;
    /**
     * Label Top Dots
     */
    label_top_dots: number | null;
    /**
     * Left Shift Dots
     */
    left_shift_dots: number | null;
    tracking: MediaTracking;
    /**
     * Width Mm
     */
    width_mm: number;
};

/**
 * MediaTracking
 */
export type MediaTracking = 'gap' | 'mark' | 'continuous';

/**
 * PrintRequest
 *
 * Request body for submitting a print job.
 */
export type PrintRequest = {
    /**
     * Cut
     */
    cut?: boolean;
    /**
     * Data
     */
    data?: {
        [key: string]: string | number | number | boolean;
    };
    /**
     * Printer
     */
    printer: string;
    /**
     * Reference
     */
    reference?: string | null;
    /**
     * Template
     */
    template: string;
};

/**
 * PrinterResponse
 */
export type PrinterResponse = {
    /**
     * Cutter Enabled
     */
    cutter_enabled: boolean;
    /**
     * Device Path
     */
    device_path: string | null;
    error: ErrorDetail | null;
    /**
     * Id
     */
    id: string;
    /**
     * Last Seen At
     */
    last_seen_at: string | null;
    media: MediaResponse | null;
    /**
     * Name
     */
    name: string;
    /**
     * Pending Jobs
     */
    pending_jobs: number;
    status: PrinterStatus;
};

/**
 * PrinterStatus
 */
export type PrinterStatus = 'online' | 'offline' | 'error';

/**
 * Scope
 */
export type Scope = 'print' | 'read' | 'admin';

/**
 * TemplateCreateRequest
 *
 * Request body for creating a template.
 */
export type TemplateCreateRequest = {
    /**
     * Description
     */
    description?: string | null;
    /**
     * Gap Mm
     */
    gap_mm?: number | null;
    /**
     * Height Mm
     */
    height_mm?: number | null;
    /**
     * Id
     */
    id: string;
    /**
     * Name
     */
    name?: string | null;
    /**
     * Width Mm
     */
    width_mm?: number | null;
    /**
     * Zpl
     */
    zpl: string;
};

/**
 * TemplateDetail
 */
export type TemplateDetail = {
    /**
     * Description
     */
    description: string | null;
    /**
     * Gap Mm
     */
    gap_mm: number | null;
    /**
     * Height Mm
     */
    height_mm: number | null;
    /**
     * Id
     */
    id: string;
    /**
     * Name
     */
    name: string;
    /**
     * Placeholders
     */
    placeholders: Array<string>;
    /**
     * Width Mm
     */
    width_mm: number | null;
    /**
     * Zpl
     */
    zpl: string;
};

/**
 * TemplateSummary
 */
export type TemplateSummary = {
    /**
     * Description
     */
    description: string | null;
    /**
     * Gap Mm
     */
    gap_mm: number | null;
    /**
     * Height Mm
     */
    height_mm: number | null;
    /**
     * Id
     */
    id: string;
    /**
     * Name
     */
    name: string;
    /**
     * Placeholders
     */
    placeholders: Array<string>;
    /**
     * Width Mm
     */
    width_mm: number | null;
};

/**
 * TemplateUpdateRequest
 *
 * Request body for replacing an existing template.
 */
export type TemplateUpdateRequest = {
    /**
     * Description
     */
    description?: string | null;
    /**
     * Gap Mm
     */
    gap_mm?: number | null;
    /**
     * Height Mm
     */
    height_mm?: number | null;
    /**
     * Name
     */
    name?: string | null;
    /**
     * Width Mm
     */
    width_mm?: number | null;
    /**
     * Zpl
     */
    zpl: string;
};

export type AuthMeData = {
    body?: never;
    path?: never;
    query?: never;
    url: '/api/v1/auth/me';
};

export type AuthMeErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type AuthMeError = AuthMeErrors[keyof AuthMeErrors];

export type AuthMeResponses = {
    /**
     * Successful Response
     */
    200: AuthIdentityResponse;
};

export type AuthMeResponse = AuthMeResponses[keyof AuthMeResponses];

export type ListJobsData = {
    body?: never;
    path?: never;
    query?: {
        /**
         * Printer
         */
        printer?: string | null;
        /**
         * Status
         */
        status?: JobStatus | null;
        /**
         * Limit
         */
        limit?: number;
    };
    url: '/api/v1/jobs';
};

export type ListJobsErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type ListJobsError = ListJobsErrors[keyof ListJobsErrors];

export type ListJobsResponses = {
    /**
     * Response List Jobs
     *
     * Successful Response
     */
    200: Array<JobResponse>;
};

export type ListJobsResponse = ListJobsResponses[keyof ListJobsResponses];

export type CancelJobData = {
    body?: never;
    path: {
        /**
         * Job Id
         */
        job_id: string;
    };
    query?: never;
    url: '/api/v1/jobs/{job_id}';
};

export type CancelJobErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type CancelJobError = CancelJobErrors[keyof CancelJobErrors];

export type CancelJobResponses = {
    /**
     * Successful Response
     */
    200: JobResponse;
};

export type CancelJobResponse = CancelJobResponses[keyof CancelJobResponses];

export type GetJobData = {
    body?: never;
    path: {
        /**
         * Job Id
         */
        job_id: string;
    };
    query?: never;
    url: '/api/v1/jobs/{job_id}';
};

export type GetJobErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type GetJobError = GetJobErrors[keyof GetJobErrors];

export type GetJobResponses = {
    /**
     * Successful Response
     */
    200: JobResponse;
};

export type GetJobResponse = GetJobResponses[keyof GetJobResponses];

export type SubmitPrintData = {
    body: PrintRequest;
    path?: never;
    query?: never;
    url: '/api/v1/print';
};

export type SubmitPrintErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type SubmitPrintError = SubmitPrintErrors[keyof SubmitPrintErrors];

export type SubmitPrintResponses = {
    /**
     * Successful Response
     */
    202: JobResponse;
};

export type SubmitPrintResponse = SubmitPrintResponses[keyof SubmitPrintResponses];

export type SubmitBatchData = {
    body: BatchPrintRequest;
    path?: never;
    query?: never;
    url: '/api/v1/print/batch';
};

export type SubmitBatchErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type SubmitBatchError = SubmitBatchErrors[keyof SubmitBatchErrors];

export type SubmitBatchResponses = {
    /**
     * Successful Response
     */
    202: JobResponse;
};

export type SubmitBatchResponse = SubmitBatchResponses[keyof SubmitBatchResponses];

export type ListPrintersData = {
    body?: never;
    path?: never;
    query?: never;
    url: '/api/v1/printers';
};

export type ListPrintersErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type ListPrintersError = ListPrintersErrors[keyof ListPrintersErrors];

export type ListPrintersResponses = {
    /**
     * Response List Printers
     *
     * Successful Response
     */
    200: Array<PrinterResponse>;
};

export type ListPrintersResponse = ListPrintersResponses[keyof ListPrintersResponses];

export type GetPrinterData = {
    body?: never;
    path: {
        /**
         * Printer Id
         */
        printer_id: string;
    };
    query?: never;
    url: '/api/v1/printers/{printer_id}';
};

export type GetPrinterErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type GetPrinterError = GetPrinterErrors[keyof GetPrinterErrors];

export type GetPrinterResponses = {
    /**
     * Successful Response
     */
    200: PrinterResponse;
};

export type GetPrinterResponse = GetPrinterResponses[keyof GetPrinterResponses];

export type CalibratePrinterData = {
    body?: never;
    path: {
        /**
         * Printer Id
         */
        printer_id: string;
    };
    query?: never;
    url: '/api/v1/printers/{printer_id}/calibrate';
};

export type CalibratePrinterErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type CalibratePrinterError = CalibratePrinterErrors[keyof CalibratePrinterErrors];

export type CalibratePrinterResponses = {
    /**
     * Successful Response
     */
    200: CalibrationResponse;
};

export type CalibratePrinterResponse = CalibratePrinterResponses[keyof CalibratePrinterResponses];

export type TestPrintData = {
    body?: never;
    path: {
        /**
         * Printer Id
         */
        printer_id: string;
    };
    query?: never;
    url: '/api/v1/printers/{printer_id}/test-print';
};

export type TestPrintErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type TestPrintError = TestPrintErrors[keyof TestPrintErrors];

export type TestPrintResponses = {
    /**
     * Successful Response
     */
    202: JobResponse;
};

export type TestPrintResponse = TestPrintResponses[keyof TestPrintResponses];

export type ListTemplatesData = {
    body?: never;
    path?: never;
    query?: never;
    url: '/api/v1/templates';
};

export type ListTemplatesErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type ListTemplatesError = ListTemplatesErrors[keyof ListTemplatesErrors];

export type ListTemplatesResponses = {
    /**
     * Response List Templates
     *
     * Successful Response
     */
    200: Array<TemplateSummary>;
};

export type ListTemplatesResponse = ListTemplatesResponses[keyof ListTemplatesResponses];

export type CreateTemplateData = {
    body: TemplateCreateRequest;
    path?: never;
    query?: never;
    url: '/api/v1/templates';
};

export type CreateTemplateErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type CreateTemplateError = CreateTemplateErrors[keyof CreateTemplateErrors];

export type CreateTemplateResponses = {
    /**
     * Successful Response
     */
    201: TemplateDetail;
};

export type CreateTemplateResponse = CreateTemplateResponses[keyof CreateTemplateResponses];

export type DeleteTemplateData = {
    body?: never;
    path: {
        /**
         * Template Id
         */
        template_id: string;
    };
    query?: never;
    url: '/api/v1/templates/{template_id}';
};

export type DeleteTemplateErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type DeleteTemplateError = DeleteTemplateErrors[keyof DeleteTemplateErrors];

export type DeleteTemplateResponses = {
    /**
     * Successful Response
     */
    204: void;
};

export type DeleteTemplateResponse = DeleteTemplateResponses[keyof DeleteTemplateResponses];

export type GetTemplateData = {
    body?: never;
    path: {
        /**
         * Template Id
         */
        template_id: string;
    };
    query?: never;
    url: '/api/v1/templates/{template_id}';
};

export type GetTemplateErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type GetTemplateError = GetTemplateErrors[keyof GetTemplateErrors];

export type GetTemplateResponses = {
    /**
     * Successful Response
     */
    200: TemplateDetail;
};

export type GetTemplateResponse = GetTemplateResponses[keyof GetTemplateResponses];

export type UpdateTemplateData = {
    body: TemplateUpdateRequest;
    path: {
        /**
         * Template Id
         */
        template_id: string;
    };
    query?: never;
    url: '/api/v1/templates/{template_id}';
};

export type UpdateTemplateErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type UpdateTemplateError = UpdateTemplateErrors[keyof UpdateTemplateErrors];

export type UpdateTemplateResponses = {
    /**
     * Successful Response
     */
    200: TemplateDetail;
};

export type UpdateTemplateResponse = UpdateTemplateResponses[keyof UpdateTemplateResponses];

export type HealthzData = {
    body?: never;
    path?: never;
    query?: never;
    url: '/healthz';
};

export type HealthzErrors = {
    /**
     * Bad Request
     */
    400: ErrorResponse;
    /**
     * Unauthorized
     */
    401: ErrorResponse;
    /**
     * Forbidden
     */
    403: ErrorResponse;
    /**
     * Not Found
     */
    404: ErrorResponse;
    /**
     * Conflict
     */
    409: ErrorResponse;
    /**
     * Content Too Large
     */
    413: ErrorResponse;
    /**
     * Unprocessable Content
     */
    422: ErrorResponse;
    /**
     * Too Many Requests
     */
    429: ErrorResponse;
    /**
     * Internal Server Error
     */
    500: ErrorResponse;
    /**
     * Bad Gateway
     */
    502: ErrorResponse;
    /**
     * Service Unavailable
     */
    503: ErrorResponse;
};

export type HealthzError = HealthzErrors[keyof HealthzErrors];

export type HealthzResponses = {
    /**
     * Successful Response
     */
    200: HealthResponse;
};

export type HealthzResponse = HealthzResponses[keyof HealthzResponses];
