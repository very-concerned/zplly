"""HTTP endpoints for printing, jobs, printers, and templates."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi import status as http_status

from zplly.api.auth import require_authenticated, require_scope
from zplly.api.schemas import (
    AuthIdentityResponse,
    BatchPrintRequest,
    CalibrationResponse,
    HealthResponse,
    JobResponse,
    PrinterResponse,
    PrintRequest,
    TemplateCreateRequest,
    TemplateDetail,
    TemplateSummary,
    TemplateUpdateRequest,
)
from zplly.auth import ApiKeyIdentity, Scope
from zplly.errors import JobNotFoundError, PrinterNotFoundError, TemplateNotFoundError
from zplly.jobs import JobStatus
from zplly.manager import BatchItem, PrintManager

router = APIRouter()


def get_manager(request: Request) -> PrintManager:
    manager: object = getattr(request.app.state, "manager", None)
    if not isinstance(manager, PrintManager):
        raise RuntimeError("print manager is not configured on the application")
    return manager


ManagerDep = Annotated[PrintManager, Depends(get_manager)]
AuthAny = Annotated[ApiKeyIdentity, Depends(require_authenticated)]
AuthPrint = Annotated[ApiKeyIdentity, Depends(require_scope(Scope.PRINT))]
AuthRead = Annotated[ApiKeyIdentity, Depends(require_scope(Scope.READ))]
AuthAdmin = Annotated[ApiKeyIdentity, Depends(require_scope(Scope.ADMIN))]


@router.get(
    "/healthz",
    response_model=HealthResponse,
    tags=["system"],
    operation_id="healthz",
)
async def healthz() -> HealthResponse:
    return HealthResponse()


@router.get(
    "/api/v1/auth/me",
    response_model=AuthIdentityResponse,
    tags=["auth"],
    operation_id="auth_me",
)
async def auth_me(auth: AuthAny) -> AuthIdentityResponse:
    return AuthIdentityResponse.from_identity(auth)


@router.post(
    "/api/v1/print",
    response_model=JobResponse,
    status_code=http_status.HTTP_202_ACCEPTED,
    tags=["printing"],
    operation_id="submit_print",
)
async def submit_print(
    payload: PrintRequest,
    manager: ManagerDep,
    _auth: AuthPrint,
) -> JobResponse:
    view = manager.submit(
        printer_id=payload.printer,
        template_id=payload.template,
        data=payload.data,
        cut=payload.cut,
        reference=payload.reference,
    )
    return JobResponse.from_view(view)


@router.post(
    "/api/v1/print/batch",
    response_model=JobResponse,
    status_code=http_status.HTTP_202_ACCEPTED,
    tags=["printing"],
    operation_id="submit_batch",
)
async def submit_batch(
    payload: BatchPrintRequest,
    manager: ManagerDep,
    _auth: AuthPrint,
) -> JobResponse:
    items = [BatchItem(template_id=item.template, data=item.data) for item in payload.items]
    view = manager.submit_batch(
        printer_id=payload.printer,
        items=items,
        cut=payload.cut,
        reference=payload.reference,
    )
    return JobResponse.from_view(view)


@router.get(
    "/api/v1/jobs",
    response_model=list[JobResponse],
    tags=["jobs"],
    operation_id="list_jobs",
)
async def list_jobs(
    manager: ManagerDep,
    _auth: AuthRead,
    printer: str | None = None,
    status: Annotated[JobStatus | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[JobResponse]:
    return [
        JobResponse.from_view(view)
        for view in manager.list_jobs(printer_id=printer, status=status, limit=limit)
    ]


@router.get(
    "/api/v1/jobs/{job_id}",
    response_model=JobResponse,
    tags=["jobs"],
    operation_id="get_job",
)
async def get_job(job_id: str, manager: ManagerDep, _auth: AuthRead) -> JobResponse:
    view = manager.get_job(job_id)
    if view is None:
        raise JobNotFoundError(job_id)
    return JobResponse.from_view(view)


@router.delete(
    "/api/v1/jobs/{job_id}",
    response_model=JobResponse,
    tags=["jobs"],
    operation_id="cancel_job",
)
async def cancel_job(job_id: str, manager: ManagerDep, _auth: AuthPrint) -> JobResponse:
    return JobResponse.from_view(manager.cancel_job(job_id))


@router.get(
    "/api/v1/printers",
    response_model=list[PrinterResponse],
    tags=["printers"],
    operation_id="list_printers",
)
async def list_printers(manager: ManagerDep, _auth: AuthRead) -> list[PrinterResponse]:
    return [PrinterResponse.from_view(view) for view in manager.list_printers()]


@router.get(
    "/api/v1/printers/{printer_id}",
    response_model=PrinterResponse,
    tags=["printers"],
    operation_id="get_printer",
)
async def get_printer(printer_id: str, manager: ManagerDep, _auth: AuthRead) -> PrinterResponse:
    view = manager.get_printer(printer_id)
    if view is None:
        raise PrinterNotFoundError(printer_id)
    return PrinterResponse.from_view(view)


@router.post(
    "/api/v1/printers/{printer_id}/calibrate",
    response_model=CalibrationResponse,
    tags=["printers"],
    operation_id="calibrate_printer",
)
async def calibrate_printer(
    printer_id: str, manager: ManagerDep, _auth: AuthAdmin
) -> CalibrationResponse:
    result = await manager.calibrate_printer(printer_id)
    return CalibrationResponse.from_result(result)


@router.post(
    "/api/v1/printers/{printer_id}/test-print",
    response_model=JobResponse,
    status_code=http_status.HTTP_202_ACCEPTED,
    tags=["printers"],
    operation_id="test_print",
)
async def test_print(printer_id: str, manager: ManagerDep, _auth: AuthAdmin) -> JobResponse:
    return JobResponse.from_view(manager.submit_test_print(printer_id))


@router.get(
    "/api/v1/templates",
    response_model=list[TemplateSummary],
    tags=["templates"],
    operation_id="list_templates",
)
async def list_templates(manager: ManagerDep, _auth: AuthRead) -> list[TemplateSummary]:
    return [TemplateSummary.from_template(template) for template in manager.list_templates()]


@router.post(
    "/api/v1/templates",
    response_model=TemplateDetail,
    status_code=http_status.HTTP_201_CREATED,
    tags=["templates"],
    operation_id="create_template",
)
async def create_template(
    payload: TemplateCreateRequest,
    manager: ManagerDep,
    response: Response,
    _auth: AuthAdmin,
) -> TemplateDetail:
    template = manager.create_template(
        payload.id,
        name=payload.name,
        description=payload.description,
        zpl=payload.zpl,
        width_mm=payload.width_mm,
        height_mm=payload.height_mm,
        gap_mm=payload.gap_mm,
    )
    response.headers["Location"] = f"/api/v1/templates/{template.id}"
    return TemplateDetail.from_template(template)


@router.get(
    "/api/v1/templates/{template_id}",
    response_model=TemplateDetail,
    tags=["templates"],
    operation_id="get_template",
)
async def get_template(template_id: str, manager: ManagerDep, _auth: AuthRead) -> TemplateDetail:
    template = manager.get_template(template_id)
    if template is None:
        raise TemplateNotFoundError(template_id)
    return TemplateDetail.from_template(template)


@router.put(
    "/api/v1/templates/{template_id}",
    response_model=TemplateDetail,
    tags=["templates"],
    operation_id="update_template",
)
async def update_template(
    template_id: str,
    payload: TemplateUpdateRequest,
    manager: ManagerDep,
    _auth: AuthAdmin,
) -> TemplateDetail:
    template = manager.update_template(
        template_id,
        name=payload.name,
        description=payload.description,
        zpl=payload.zpl,
        width_mm=payload.width_mm,
        height_mm=payload.height_mm,
        gap_mm=payload.gap_mm,
    )
    return TemplateDetail.from_template(template)


@router.delete(
    "/api/v1/templates/{template_id}",
    status_code=http_status.HTTP_204_NO_CONTENT,
    response_class=Response,
    tags=["templates"],
    operation_id="delete_template",
)
async def delete_template(
    template_id: str,
    manager: ManagerDep,
    _auth: AuthAdmin,
) -> Response:
    manager.delete_template(template_id)
    return Response(status_code=http_status.HTTP_204_NO_CONTENT)
