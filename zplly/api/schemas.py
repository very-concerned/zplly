"""Pydantic models for HTTP request and response bodies."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from zplly.auth import ApiKeyIdentity, Scope
from zplly.config import MediaConfig, MediaTracking
from zplly.jobs import BlockedReason, JobKind, JobStatus, JobView
from zplly.manager import CalibrationResult, PrinterView
from zplly.printers.base import PrinterStatus
from zplly.templates import Template


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"


class AuthIdentityResponse(BaseModel):
    name: str
    scopes: list[Scope]

    @classmethod
    def from_identity(cls, identity: ApiKeyIdentity) -> AuthIdentityResponse:
        return cls(
            name=identity.name,
            scopes=sorted(identity.scopes, key=lambda item: item.value),
        )


class PrintRequest(BaseModel):
    """Request body for submitting a print job."""

    model_config = ConfigDict(extra="forbid", strict=True)

    printer: str = Field(min_length=1, max_length=64)
    template: str = Field(min_length=1, max_length=64)
    data: dict[str, str | int | float | bool] = Field(default_factory=dict)
    cut: bool = False
    reference: str | None = Field(default=None, min_length=1, max_length=256)


class BatchItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    template: str = Field(min_length=1, max_length=64)
    data: dict[str, str | int | float | bool] = Field(default_factory=dict)


class BatchPrintRequest(BaseModel):
    """Request body for submitting an ordered batch of labels."""

    model_config = ConfigDict(extra="forbid", strict=True)

    printer: str = Field(min_length=1, max_length=64)
    items: list[BatchItemRequest] = Field(min_length=1, max_length=100)
    cut: bool = False
    reference: str | None = Field(default=None, min_length=1, max_length=256)


class JobResponse(BaseModel):
    id: str
    status: JobStatus
    printer: str
    template: str
    reference: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    bytes_total: int
    bytes_written: int | None
    error: ErrorDetail | None
    blocked_reason: BlockedReason | None
    kind: JobKind
    item_count: int

    @classmethod
    def from_view(cls, view: JobView) -> JobResponse:
        return cls(
            id=view.id,
            status=view.status,
            printer=view.printer_id,
            template=view.template_id,
            reference=view.reference,
            created_at=view.created_at,
            started_at=view.started_at,
            finished_at=view.finished_at,
            bytes_total=view.total_bytes,
            bytes_written=view.bytes_written,
            error=(
                None
                if view.error is None
                else ErrorDetail(code=view.error.code, message=view.error.message)
            ),
            blocked_reason=view.blocked_reason,
            kind=view.kind,
            item_count=view.item_count,
        )


class MediaResponse(BaseModel):
    tracking: MediaTracking
    width_mm: float
    height_mm: float
    dpmm: int
    gap_mm: float | None
    label_top_dots: int | None
    left_shift_dots: int | None

    @classmethod
    def from_config(cls, media: MediaConfig) -> MediaResponse:
        return cls(
            tracking=media.tracking,
            width_mm=media.width_mm,
            height_mm=media.height_mm,
            dpmm=media.dpmm,
            gap_mm=media.gap_mm,
            label_top_dots=media.label_top_dots,
            left_shift_dots=media.left_shift_dots,
        )


class PrinterResponse(BaseModel):
    id: str
    name: str
    status: PrinterStatus
    device_path: str | None
    pending_jobs: int
    last_seen_at: datetime | None
    error: ErrorDetail | None
    media: MediaResponse | None
    cutter_enabled: bool

    @classmethod
    def from_view(cls, view: PrinterView) -> PrinterResponse:
        return cls(
            id=view.id,
            name=view.name,
            status=view.status,
            device_path=view.device_path,
            pending_jobs=view.pending_jobs,
            last_seen_at=view.last_seen_at,
            error=(
                None
                if view.error is None
                else ErrorDetail(code=view.error.code, message=view.error.message)
            ),
            media=(None if view.media is None else MediaResponse.from_config(view.media)),
            cutter_enabled=view.cutter_enabled,
        )


class CalibrationResponse(BaseModel):
    printer: str
    bytes_written: int
    message: str

    @classmethod
    def from_result(cls, result: CalibrationResult) -> CalibrationResponse:
        return cls(
            printer=result.printer_id,
            bytes_written=result.bytes_written,
            message=result.message,
        )


class TemplateSummary(BaseModel):
    id: str
    name: str
    description: str | None
    width_mm: float | None
    height_mm: float | None
    gap_mm: float | None
    placeholders: list[str]

    @classmethod
    def from_template(cls, template: Template) -> TemplateSummary:
        return cls(
            id=template.id,
            name=template.name,
            description=template.description,
            width_mm=template.width_mm,
            height_mm=template.height_mm,
            gap_mm=template.gap_mm,
            placeholders=list(template.compiled.placeholders),
        )


class TemplateDetail(TemplateSummary):
    zpl: str

    @classmethod
    def from_template(cls, template: Template) -> TemplateDetail:
        return cls(
            id=template.id,
            name=template.name,
            description=template.description,
            width_mm=template.width_mm,
            height_mm=template.height_mm,
            gap_mm=template.gap_mm,
            placeholders=list(template.compiled.placeholders),
            zpl=template.zpl,
        )


class TemplateCreateRequest(BaseModel):
    """Request body for creating a template."""

    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(min_length=1, max_length=64)
    name: str | None = None
    description: str | None = None
    width_mm: float | None = None
    height_mm: float | None = None
    gap_mm: float | None = None
    zpl: str


class TemplateUpdateRequest(BaseModel):
    """Request body for replacing an existing template."""

    model_config = ConfigDict(extra="forbid", strict=True)

    name: str | None = None
    description: str | None = None
    width_mm: float | None = None
    height_mm: float | None = None
    gap_mm: float | None = None
    zpl: str
