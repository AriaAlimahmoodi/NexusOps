"""Local Persian UI for existing and newly published datasets."""
import logging
from contextlib import asynccontextmanager
import os
import re
import time
from datetime import datetime, timezone
from urllib.parse import quote, urlsplit
from pathlib import Path
from threading import BoundedSemaphore, Lock, Timer
from collections import OrderedDict
import csv
import hmac
import hashlib
import json
from time import monotonic
from starlette.concurrency import run_in_threadpool
import asyncio
from functools import wraps
from inspect import iscoroutinefunction, signature
from typing import Literal
from uuid import uuid4

import httpx
from elasticsearch import ApiError, ConflictError, NotFoundError, TransportError
from tools.persian_ui.chart_results import CHART_RESULTS_INDEX, top_skill_documents
from elastic_transport import TransportError
from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from elasticsearch.helpers import scan

from contextlib import closing
from tools.adapters.registry import FinalizedUpload, create_default_adapter_registry
from tools.computational_engine.skill_ids import canonical
from tools.dataset_registry import get_dataset_index
from tools.computational_engine.service import answer, uses_local_evidence
from tools.persian_ui import datasets, education_chat, market_chat, posting_stage, student_outcomes_chat, synthetic_postings
from tools.persian_ui.temporary_items import TemporaryItems, TemporaryStorageFull
from tools.persian_ui.api_hosts import ApiHostRegistry, normalize_host
from tools.runtime.runtime_logging import configure_component_logging, resolve_request_id
from tools.persian_ui import data_gateway

STATIC = Path(__file__).with_name("static")
ui_logger = configure_component_logging("nexusops.ui")
PUBLICATION_LOCK = Lock()
POSTING_UPLOADS = BoundedSemaphore(2)
INTAKE_UPLOADS = BoundedSemaphore(2)
COURSE_SKILL_QUESTION = re.compile(
    r"کدام\s+درس[\s‌-]*ها(?:یی?)?\s+(?P<skill>.+?)\s+(?:را\s+)?"
    r"(?:آموزش\s+می[\s‌-]*دهند|تدریس\s+می[\s‌-]*کنند)\s*[؟?]?"
)


IntakeSchema = Literal["phase17-skill-course-v1", "synthetic-job-postings-v1"]


class ApiSource(BaseModel):
    schema_id: IntakeSchema = datasets.SCHEMA
    url: str = Field(max_length=2048)
    records_path: str = Field(default="", max_length=200)


class MappingReview(BaseModel):
    draft_id: str = Field(max_length=32)
    dataset_id: str = Field(max_length=64)
    title: str = Field(max_length=120)
    skill_field: str = ""
    course_field: str = ""


class Approval(BaseModel):
    review_id: str = Field(max_length=32)
    artifact_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    approved: Literal[True]


class LegacyRecoveryRequest(BaseModel):
    review_id: str = Field(max_length=32)
    artifact_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    approved: Literal[True]


class GatewayReviewRequest(BaseModel):
    draft_id: str = Field(max_length=32)
    collection_batch: str = Field(min_length=1, max_length=200)
    field_mapping: dict[str, str] | None = Field(default=None, max_length=1024)
    dataset_id: str | None = Field(default=None, pattern=r"^nexusops_di7_[a-z0-9_]+$", max_length=63)
    contract_version: str | None = Field(default=None, pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$", max_length=32)
    contract_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")


class GatewaySemanticMappingRequest(BaseModel):
    draft_id: str = Field(max_length=32)


class GatewayApproval(BaseModel):
    review_id: str = Field(max_length=32)
    artifact_digest: str = Field(pattern=r"^[0-9a-f]{64}$")


class GatewayRecoveryRequest(BaseModel):
    artifact_digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    approved: Literal[True]


class GatewayApiSource(BaseModel):
    url: str = Field(max_length=2048)
    records_path: str = Field(default="", max_length=200)
    dataset_id: str | None = Field(default=None, pattern=r"^nexusops_di7_[a-z0-9_]+$", max_length=63)
    contract_version: str | None = Field(default=None, pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$", max_length=32)
    contract_digest: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    field_mapping: dict[str, str] | None = Field(default=None, max_length=1024)


class DynamicContractDraftRequest(BaseModel):
    contract: dict = Field(max_length=64)


class DynamicContractApprovalRequest(BaseModel):
    dataset_id: str = Field(pattern=r"^nexusops_di7_[a-z0-9_]+$", max_length=63)
    contract_version: str = Field(pattern=r"^[0-9]+\.[0-9]+\.[0-9]+$", max_length=32)
    contract_digest: str = Field(pattern=r"^[a-f0-9]{64}$")


class ApiHostChange(BaseModel):
    host: str = Field(min_length=1, max_length=253)


class V1RelayGrant(BaseModel):
    grant: str = Field(min_length=43, max_length=43, pattern=r"^[A-Za-z0-9_-]+$")


class ChatQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    dataset_id: str = Field(default="", max_length=64)
    session_id: str = Field(default="", max_length=128)


class V1ProposalHandoff(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=1000)
    proposal: str = Field(min_length=1, max_length=65536)
    session_id: str = Field(default="", max_length=128, pattern=r"^[A-Za-z0-9._:-]*$")


class V1FollowupRecovery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=1000)
    session_id: str = Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9._:-]+$")


def get_temporary_item(store, key, *, owner):
    try:
        return store.get(key, owner=owner)
    except KeyError:
        raise HTTPException(404, "بازبینی موقت منقضی شده است. داده را دوباره دریافت کنید.") from None


class PostingItems:
    def __init__(self):
        self.items = OrderedDict()
        self.lock = Lock()

    def _expire(self, key):
        with self.lock:
            self._remove(key)

    def clear(self):
        with self.lock:
            for key in tuple(self.items):
                self._remove(key)

    def _remove(self, key):
        entry = self.items.pop(key, None)
        if entry:
            entry[2].cancel()

    def put(self, item, *, owner):
        key = uuid4().hex
        timer = Timer(1800, self._expire, args=(key,))
        timer.daemon = True
        with self.lock:
            self.items[key] = (monotonic() + 1800, item, timer, owner)
            while len(self.items) > 8:
                self._remove(next(iter(self.items)))
            timer.start()
        return key

    def get(self, key, *, owner, consume=False):
        with self.lock:
            expiry, value, _, item_owner = self.items.get(key, (0, None, None, None))
            if expiry <= monotonic():
                self._remove(key)
                raise HTTPException(404, "بازبینی موقت منقضی شده است. داده را دوباره دریافت کنید.")
            if item_owner != owner:
                raise HTTPException(404, "بازبینی موقت منقضی شده است. داده را دوباره دریافت کنید.")
            if consume:
                self._remove(key)
            return value


def elasticsearch_client():
    from config import get_serving_elasticsearch_client as get_elasticsearch_client

    return get_elasticsearch_client()


CATALOG_QUESTIONS = {"فهرست دروس", "فهرست درس‌ها", "فهرست دروس کاتالوگ"}


def is_course_discovery(question):
    return question.rstrip("؟? .") in CATALOG_QUESTIONS or bool(COURSE_SKILL_QUESTION.fullmatch(question))


def discover_courses(client, question):
    if question.rstrip("؟? .") in CATALOG_QUESTIONS:
        hits = scan(client, index=get_dataset_index("curriculum_catalog", "real"),
                    query={"query": {"term": {"data_classification": "real"}}},
                    allow_partial_search_results=False)
        rows = sorted((hit["_source"] for hit in hits),
                      key=lambda row: (row["program_id"], row["course_id"], row["collection_batch"]))
        titles = {row["course_name"] for row in rows}
    else:
        match = COURSE_SKILL_QUESTION.fullmatch(question)
        if match is None:
            raise ValueError("Expected a course catalog or course skill question.")
        skill = match["skill"]
        try:
            skill_id = canonical(skill)
            if not skill_id:
                raise ValueError("A skill is required.")
            hits = scan(
                client,
                index=get_dataset_index("course_skill_evidence", "real"),
                allow_partial_search_results=False,
                query={"query": {"term": {"skill_id": skill_id}}},
            )
            rows = [hit["_source"] for hit in hits]
        except NotFoundError:
            rows = []
        titles = {
            f"{row['course_name']} ({row['course_id']})"
            if row.get("course_name") else str(row["course_id"])
            for row in rows
        }
    summary = "\n".join(sorted(titles)) if titles else "شاهد درسی مرتبط پیدا نشد."
    return {"answer": summary, "evidence": {"courses": rows}}


def ask_n8n(url, question, dataset_id="", session_id=""):
    session_id = session_id or uuid4().hex
    loopback = urlsplit(url).hostname in {"localhost", "127.0.0.1", "::1"}
    try:
        response = httpx.post(url, json={
            "action": "sendMessage", "chatInput": question, "sessionId": session_id,
            "datasetId": dataset_id,
        }, timeout=httpx.Timeout(420, connect=5), follow_redirects=False, trust_env=not loopback)
        response.raise_for_status()
    except httpx.TimeoutException:
        raise HTTPException(504, "مهلت انتظار پاسخ n8n تمام شد. وضعیت اجرای همان سؤال را در Executions بررسی کنید.") from None
    except httpx.HTTPStatusError as exc:
        raise HTTPException(502, f"آدرس چت n8n وضعیت HTTP {exc.response.status_code} برگرداند.") from None
    except httpx.RequestError as exc:
        raise HTTPException(502, f"ارتباط با چت n8n برقرار نشد ({type(exc).__name__}).") from None
    try:
        payload = response.json()
    except ValueError:
        content_type = response.headers.get("content-type", "").split(";", 1)[0]
        raise HTTPException(502, f"پاسخ n8n به‌صورت JSON نبود ({content_type or 'unknown'}).") from None
    if isinstance(payload, list) and len(payload) == 1:
        payload = payload[0]
    if not isinstance(payload, dict):
        raise HTTPException(502, "ساختار پاسخ n8n معتبر نیست.")
    output = payload.get("output") or payload.get("text")
    if not isinstance(output, str) or not output.strip():
        raise HTTPException(502, "متن پاسخ در خروجی n8n پیدا نشد.")
    return {"answer": output, "dataset_id": payload.get("datasetId"),
            "trace_id": payload.get("traceId"), "execution_id": payload.get("executionId"),
            "evidence": {
        "n8n_session_id": session_id, "trace_id": payload.get("traceId"),
        "successful_results": payload.get("successfulResults"),
        "failed_results": payload.get("failedResults"),
        **(payload["evidence"] if isinstance(payload.get("evidence"), dict) else {}),
    }}


def create_app(client_factory=elasticsearch_client, *, v1_conversation_service=None, v1_n8n_relay=None,
               v1_model_gateway=None, v1_model_adapter_token=None, state_file=None, lifespan=None,
               intake_relay=None):
    n8n_url = os.getenv("NEXUSOPS_N8N_CHAT_URL", "").strip()
    if n8n_url:
        endpoint = urlsplit(n8n_url)
        if (endpoint.scheme not in {"http", "https"} or not endpoint.hostname
                or endpoint.username or endpoint.password or endpoint.fragment
                or not endpoint.path.startswith("/webhook/") or not endpoint.path.endswith("/chat")):
            raise ValueError("NEXUSOPS_N8N_CHAT_URL must be a Production chat URL.")
    @asynccontextmanager
    async def app_lifespan(application):
        try:
            if lifespan is None:
                yield
            else:
                async with lifespan(application) as state:
                    yield state
        finally:
            for temporary in (posting_drafts, posting_reviews, gateway_drafts, gateway_reviews):
                temporary.clear()

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=app_lifespan)
    app.add_middleware(TrustedHostMiddleware,
                       allowed_hosts=["localhost", "127.0.0.1", "[::1]", "testserver", "ui"])
    if v1_model_gateway is not None and v1_model_adapter_token:
        from tools.persian_ui.v1_n8n_model_gateway import build_router
        app.include_router(build_router(v1_model_gateway, v1_model_adapter_token))

    @app.middleware("http")
    async def request_observability(http_request: Request, call_next):
        request_id = resolve_request_id(http_request.headers)
        http_request.state.request_id = request_id
        started_at = time.perf_counter()
        try:
            response = await call_next(http_request)
        except Exception as exc:
            ui_logger.exception(
                "UI request failed",
                extra={
                    "request_id": request_id,
                    "http_method": http_request.method,
                    "http_path": http_request.url.path,
                    "http_status": 500,
                    "error_type": type(exc).__name__,
                    "duration_ms": round((time.perf_counter() - started_at) * 1000, 3),
                },
            )
            raise
        response.headers["X-Request-ID"] = request_id
        ui_logger.info(
            "UI request completed",
            extra={
                "request_id": request_id,
                "http_method": http_request.method,
                "http_path": http_request.url.path,
                "http_status": response.status_code,
                "duration_ms": round((time.perf_counter() - started_at) * 1000, 3),
            },
        )
        return response
    app.mount("/assets", StaticFiles(directory=STATIC), name="assets")

    @app.exception_handler(TemporaryStorageFull)
    async def temporary_storage_full_handler(_request, _error):
        from fastapi.responses import JSONResponse
        return JSONResponse(status_code=507, content={"detail": str(_error)})

    state_file = Path(state_file or os.getenv("NEXUSOPS_UI_STATE_FILE") or (
        Path.home() / ".nexusops" / "persian-ui-state.sqlite3"
    )).expanduser().resolve()
    drafts = TemporaryItems(state_file, "draft")
    reviews = TemporaryItems(state_file, "review")
    api_hosts = ApiHostRegistry(
        state_file, bootstrap_hosts=os.getenv("NEXUSOPS_INGEST_API_HOSTS", "")
    )
    from tools.conversation_memory import ConversationOwners
    intake_owners = v1_conversation_service.owners if v1_conversation_service is not None else ConversationOwners(state_file)
    app.state.ui_state_file = state_file
    app.state.intake_owners = intake_owners

    def intake_owner(request: Request):
        scheme, _, credential = request.headers.get("Authorization", "").partition(" ")
        if scheme.casefold() != "bearer" or not credential:
            raise HTTPException(401, "Authentication required.")
        try:
            memory = intake_owners.authenticate(credential)
            return memory.authenticated_owner
        except PermissionError:
            raise HTTPException(401, "Authentication required.") from None

    def intake_upload_slot():
        if not INTAKE_UPLOADS.acquire(blocking=False):
            raise HTTPException(429, "File intake capacity is busy; retry after an upload completes.")
        try:
            yield
        finally:
            INTAKE_UPLOADS.release()

    if intake_relay is None and (intake_webhook := os.getenv("NEXUSOPS_INTAKE_N8N_WEBHOOK", "").strip()):
        from tools.persian_ui.n8n_intake_relay import IntakeRelay
        intake_relay = IntakeRelay(intake_webhook)

    def orchestrate_intake(handler):
        relay = intake_relay
        if relay is None:
            return handler
        handler_signature = signature(handler)

        @wraps(handler)
        async def routed(*args, **kwargs):
            from tools.persian_ui.n8n_intake_relay import IntakeRelayUnavailable
            arguments = handler_signature.bind(*args, **kwargs).arguments
            http_request = next(value for value in arguments.values() if isinstance(value, Request))
            intake_owner(http_request)
            loop = asyncio.get_running_loop()

            def execute():
                intake_owner(http_request)
                if iscoroutinefunction(handler):
                    return asyncio.run_coroutine_threadsafe(handler(*args, **kwargs), loop).result()
                return handler(*args, **kwargs)

            try:
                return await asyncio.to_thread(relay.dispatch, execute)
            except IntakeRelayUnavailable:
                raise HTTPException(503, "Intake workflow could not confirm completion.") from None

        return routed

    if intake_relay is not None:
        @app.post("/api/gateway/n8n/redeem")
        async def redeem_intake(request: Request):
            try:
                body = await request.json()
                grant = body.get("grant") if isinstance(body, dict) else None
            except ValueError:
                grant = None
            if not isinstance(grant, str) or len(grant) != 43:
                raise HTTPException(404, "Unknown intake grant.")
            try:
                result = await asyncio.to_thread(intake_relay.redeem, grant)
            except LookupError:
                raise HTTPException(404, "Unknown intake grant.") from None
            if isinstance(result, dict):
                return JSONResponse(result)
            return Response(status_code=204)

    posting_drafts = PostingItems()
    posting_reviews = PostingItems()
    posting_generation = 0
    gateway_drafts = PostingItems()
    gateway_reviews = PostingItems()
    from tools.persian_ui.publication_ledger import PublicationLedger, PublicationInProgress
    publication_ledger = PublicationLedger(state_file)

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    def require_api_host_admin(request: Request):
        expected = os.getenv("NEXUSOPS_INGEST_API_ADMIN_TOKEN", "")
        provided = request.headers.get("X-NexusOps-Admin-Token", "")
        if not expected:
            raise HTTPException(503, "مدیر سیستم باید یک‌بار رمز مدیریت دامنه‌های API را در استقرار تنظیم کند.")
        if not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
            raise HTTPException(403, "رمز مدیریت دامنه‌های API معتبر نیست.")

    @app.get("/api/gateway/api-hosts")
    def list_api_hosts():
        return {"hosts": api_hosts.list(),
                "management_enabled": bool(os.getenv("NEXUSOPS_INGEST_API_ADMIN_TOKEN", ""))}

    @app.post("/api/gateway/api-hosts")
    def add_api_host(request: Request, change: ApiHostChange):
        require_api_host_admin(request)
        try:
            host = api_hosts.add(change.host)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return {"host": host, "hosts": api_hosts.list()}

    @app.delete("/api/gateway/api-hosts/{host}")
    def remove_api_host(request: Request, host: str):
        require_api_host_admin(request)
        try:
            normalized = normalize_host(host)
            removed = api_hosts.remove(normalized)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return {"host": normalized, "removed": removed, "hosts": api_hosts.list()}

    def save_draft(source_spec, kind, source, schema_id, owner, *, upload=None):
        try:
            from tools.adapters.registry import create_default_adapter_registry
            registry = create_default_adapter_registry()
            records = (registry.iter_finalized_upload(kind, source_spec, upload)
                       if upload is not None else registry.iter_records(kind, source_spec))
            with closing(records):
                rows = [dict(row) for row in records]
            if not rows:
                raise ValueError("ورودی رکورد قابل انتشار ندارد.")
            receipt = source_spec.receipt
            draft = {"rows": rows, "columns": sorted({key for row in rows for key in row}),
                     "source": {"kind": source_spec.source_kind, "name": source,
                                "sha256": receipt.sha256}}
            draft["schema_id"] = schema_id
            if schema_id == synthetic_postings.SCHEMA:
                reviewed = synthetic_postings.review_postings(
                    draft, synthetic_postings.IRAN_CE_POSTINGS_ID, "Preview"
                )
                draft["rows"] = reviewed["data"]["records"]
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return {"draft_id": drafts.put(draft, owner=owner), "columns": draft["columns"], "row_count": len(draft["rows"]),
                "sample": draft["rows"][:3], "source": draft["source"]}

    @app.post("/api/intake/file")
    async def intake_file(request: Request, kind: Literal["csv", "json"], records_path: str = "", filename: str = "",
                          schema_id: IntakeSchema = datasets.SCHEMA,
                          owner: str = Depends(intake_owner),
                          _upload_slot: None = Depends(intake_upload_slot)):
        if request.headers.get("content-type") != "application/octet-stream":
            raise HTTPException(415, "فایل را از بخش دریافت داده انتخاب کنید.")
        if schema_id == synthetic_postings.SCHEMA and kind == "csv":
            if not POSTING_UPLOADS.acquire(blocking=False):
                raise HTTPException(429, "Posting upload capacity is busy.")
            try:
                with FinalizedUpload("csv") as upload:
                    total = 0
                    async for chunk in request.stream():
                        total += len(chunk)
                        if total > posting_stage.MAX_BYTES:
                            raise HTTPException(413, "حداکثر اندازهٔ فایل ۵۰۰ مگابایت (۵۲۴٬۲۸۸٬۰۰۰ بایت) است.")
                        upload.write(chunk)
                    safe_name = filename.replace(chr(92), "/").rsplit("/", 1)[-1][:200]
                    source_spec = upload.finalize(source_name=safe_name)
                    raw_rows = create_default_adapter_registry().iter_finalized_upload("csv", source_spec, upload)
                    with closing(raw_rows):
                        try:
                            first = next(raw_rows)
                        except StopIteration:
                            raise ValueError("Input contains no publishable records.") from None
                        source = {"kind": "csv", "name": safe_name, "sha256": source_spec.receipt.sha256}
                        from itertools import chain
                        stage = await run_in_threadpool(
                            posting_stage.PostingStage.from_records,
                            chain((first,), raw_rows), source, columns=first.keys(),
                        )
                        if not source_spec.receipt.complete or source_spec.receipt.sha256 != upload.fingerprint:
                            raise ValueError("File acquisition did not complete with verified content.")
            except (ValueError, csv.Error) as exc:
                raise HTTPException(422, str(exc)) from None
            finally:
                POSTING_UPLOADS.release()
            draft = {"schema_id": schema_id, "stage": stage}
            return {"draft_id": posting_drafts.put(draft, owner=owner), "columns": stage.columns, "row_count": stage.count,
                    "sample": stage.sample[:3], "source": stage.source, **stage.totals()}
        safe_name = filename.replace("\\", "/").rsplit("/", 1)[-1][:200]
        try:
            with FinalizedUpload(kind) as upload:
                total = 0
                async for chunk in request.stream():
                    total += len(chunk)
                    if total > datasets.MAX_BYTES:
                        raise HTTPException(413, "حداکثر اندازهٔ فایل ۵۰۰ مگابایت (۵۲۴٬۲۸۸٬۰۰۰ بایت) است.")
                    upload.write(chunk)
                options = {"mode": "array"} if kind == "json" else {}
                if kind == "json" and records_path:
                    options["records_path"] = records_path[:200]
                source_spec = upload.finalize(options=options, source_name=safe_name)
                return save_draft(source_spec, kind, safe_name, schema_id, owner, upload=upload)
        except HTTPException:
            raise
        except TemporaryStorageFull as exc:
            raise HTTPException(507, str(exc)) from None
        except (ValueError, KeyError, csv.Error, OSError) as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/api/intake/source")
    def intake_source(request: ApiSource, http_request: Request):
        owner = intake_owner(http_request)
        try:
            host = datasets.validate_api_url(request.url, allowed_hosts=api_hosts.list())
            from tools.adapters.base import SourceSpec
            source_spec = SourceSpec(
                request.url,
                options={"mode": "array", **({"records_path": request.records_path} if request.records_path else {})},
                source_kind="api", source_name=host,
                allowed_hosts=tuple(api_hosts.list()),
            )
            return save_draft(source_spec, "api", host, request.schema_id, owner)
        except TemporaryStorageFull as exc:
            raise HTTPException(507, str(exc)) from None
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None

    @app.post("/api/gateway/intake")
    @orchestrate_intake
    async def gateway_intake(request: Request, kind: Literal["csv", "json", "xlsx", "pdf"], filename: str = "",
                             dataset_id: str | None = None,
                             contract_version: str | None = None,
                             contract_digest: str | None = None,
                             owner: str = Depends(intake_owner),
                             _upload_slot: None = Depends(intake_upload_slot)):
        if request.headers.get("content-type") != "application/octet-stream":
            raise HTTPException(415, "فایل را از بخش دریافت داده انتخاب کنید.")
        safe_name = filename.replace("\\", "/").rsplit("/", 1)[-1][:200]
        selection = (dataset_id, contract_version, contract_digest)
        selected = any(part is not None for part in selection)
        try:
            if selected:
                if kind != "csv" or not all(selection):
                    raise ValueError("Versioned file intake requires CSV and a complete approved contract reference.")
                reference = GatewayReviewRequest(
                    draft_id="", collection_batch="intake", dataset_id=dataset_id,
                    contract_version=contract_version, contract_digest=contract_digest,
                )
                from tools.atomic_data_publisher import approved_publication_contract
                def verify_contract():
                    with client_factory() as client:
                        return approved_publication_contract(
                            client, reference.dataset_id, reference.contract_version, reference.contract_digest,
                        )
                contract = await run_in_threadpool(verify_contract)
            with FinalizedUpload(kind) as upload:
                total = 0
                async for chunk in request.stream():
                    for offset in range(0, len(chunk), 64 * 1024):
                        block = chunk[offset:offset + 64 * 1024]
                        total += len(block)
                        try:
                            data_gateway.enforce_byte_budget(total)
                        except ValueError:
                            raise HTTPException(413, "حداکثر اندازهٔ فایل ۵۰۰ مگابایت (۵۲۴٬۲۸۸٬۰۰۰ بایت) است.") from None
                        upload.write(block)
                if total == 0:
                    raise HTTPException(422, "ورودی در محدودهٔ اندازه است اما رکورد قابل انتشار ندارد.")
                source_spec = upload.finalize(source_name=safe_name)
                actual = data_gateway.sniff_file_format(source_spec.uri)
                if actual != kind:
                    raise HTTPException(415, f"قالب انتخاب‌شده {kind} با محتوای فایل ({actual}) سازگار نیست.")
                raw_rows = create_default_adapter_registry().iter_finalized_upload(kind, source_spec, upload)
                extraction_errors = []
                with closing(raw_rows):
                    if kind == "pdf":
                        from tools.persian_ui.pdf_templates import extract_pdf_templates
                        rows, extraction_errors = extract_pdf_templates(
                            raw_rows, source_name=safe_name, source_sha256=upload.fingerprint
                        )
                    else:
                        rows = data_gateway.RecordSpool()
                        try:
                            for row in raw_rows:
                                rows.append(dict(row))
                        except BaseException:
                            rows.close()
                            raise
                if not source_spec.receipt.complete:
                    rows.close()
                    raise ValueError("File acquisition did not complete with verified content.")
                fingerprint = source_spec.receipt.sha256
            if not len(rows) and kind != "pdf":
                raise ValueError("Input is within the byte limit but contains no publishable records.")
            columns = sorted(rows.columns)
            source = {"kind": kind, "name": safe_name, "sha256": fingerprint}
            schema_discovery = await run_in_threadpool(data_gateway.discover_intake_schema, rows)
            inference = data_gateway.infer_dataset_type(columns, rows)
            dataset_id = selection[0] if selected else inference.get("dataset_type")
            if selected:
                from tools.datasets.dynamic_contract_store import dynamic_contract_mapping
                allowed = dynamic_contract_mapping(contract)["properties"]
                if set(columns) - allowed.keys():
                    rows.close()
                    raise ValueError("CSV columns must match the approved contract field names.")
                mapping = {column: column for column in columns}
            else:
                mapping = data_gateway.suggested_mapping(dataset_id, columns)
            synthetic_stage = None
            if not selected and dataset_id == "job_postings_synthetic_iran_ce":
                synthetic_stage = await run_in_threadpool(posting_stage.PostingStage.from_records, rows, source)
            draft = {"gateway": True, "rows": rows, "columns": columns, "source": source,
                     "actual_format": kind, "inference": inference, "mapping": mapping,
                     "schema_discovery": schema_discovery,
                     "extraction_errors": extraction_errors, "posting_stage": synthetic_stage,
                     "contract_selection": selection if selected else None}
            draft_id = gateway_drafts.put(draft, owner=owner)
        except HTTPException:
            raise
        except (ValueError, KeyError, csv.Error, OSError) as exc:
            raise HTTPException(422, str(exc)) from None
        missing_fields = data_gateway.contract_missing_fields(dataset_id, mapping) if dataset_id and not selected else []
        return {"draft_id": draft_id, "columns": columns, "row_count": len(rows),
                "sample": rows.sample, "source": source, "actual_format": kind,
                "schema_discovery": schema_discovery,
                "inference_status": inference["status"], "dataset_type": dataset_id,
                "classification": inference.get("classification"),
                "destination_alias": data_gateway.SUPPORTED_DATASETS.get(dataset_id) if dataset_id is not None else None,
                "semantic_mapping_available": inference["status"] == "detected" and dataset_id in data_gateway.SEMANTIC_MAPPING_DATASETS,
                "mapping": mapping, "missing_fields": missing_fields,
                "conflicting_fields": inference.get("conflicting_fields", []),
                "diagnostics": inference.get("diagnostics", []),
                "extraction_errors": extraction_errors}

    @app.post("/api/gateway/source")
    @orchestrate_intake
    def gateway_source(request: GatewayApiSource, http_request: Request):
        owner = intake_owner(http_request)
        rows = None
        try:
            selection = (request.dataset_id, request.contract_version, request.contract_digest)
            selected = any(selection)
            if request.field_mapping and not selected:
                raise ValueError("An explicit source mapping must be pinned to an approved versioned contract.")
            contract = None
            if selected:
                if not all(selection) or not request.field_mapping:
                    raise ValueError("A versioned API source requires an approved contract and explicit field mapping.")
                from tools.atomic_data_publisher import approved_publication_contract
                with client_factory() as client:
                    contract = approved_publication_contract(client, *selection)
            host = datasets.validate_api_url(request.url, allowed_hosts=api_hosts.list())
            from tools.adapters.base import SourceSpec
            from tools.adapters.registry import create_default_adapter_registry
            receipt = {}
            options = {"mode": "array" if request.records_path else "auto",
                       "source_receipt": receipt}
            if request.records_path:
                options["records_path"] = request.records_path
            rows = data_gateway.RecordSpool()
            for row in create_default_adapter_registry().iter_records(
                "api", SourceSpec(request.url, options=options,
                                  source_kind="api", source_name=host,
                                  allowed_hosts=tuple(api_hosts.list()))
            ):
                rows.append(dict(row))
            if not len(rows):
                raise ValueError("API response contains no publishable records.")
            source_columns = sorted(rows.columns)
            mapping: dict[str, str] = {}
            if contract is not None:
                mapping = dict(request.field_mapping or {})
                mapped_rows = data_gateway.map_versioned_source_records(
                    rows, source_columns, mapping, contract
                )
                rows.close()
                rows = mapped_rows
            source = {"kind": "api", "name": host,
                      "url": SourceSpec(request.url, source_kind="api").receipt.source_location,
                      **receipt}
            columns = sorted(rows.columns)
            schema_discovery = data_gateway.discover_intake_schema(rows)
            inference = data_gateway.infer_dataset_type(columns, rows)
            dataset_id = request.dataset_id if selected else inference.get("dataset_type")
            if not selected:
                mapping = data_gateway.suggested_mapping(dataset_id, columns)
            draft = {"gateway": True, "rows": rows, "columns": columns, "source": source,
                     "actual_format": "json", "inference": inference, "mapping": mapping,
                     "schema_discovery": schema_discovery,
                     "extraction_errors": [], "posting_stage": None,
                     "contract_selection": selection if selected else None,
                     "source_columns": source_columns if selected else columns}
            if dataset_id == "job_postings_synthetic_iran_ce":
                draft["posting_stage"] = posting_stage.PostingStage.from_records(rows, source)
            draft_id = gateway_drafts.put(draft, owner=owner)
        except (ValueError, KeyError) as exc:
            if rows is not None:
                rows.close()
            if "byte limit" in str(exc).casefold():
                raise HTTPException(413, "پاسخ API از سقف مشترک ۵۰۰ مگابایت (۵۲۴٬۲۸۸٬۰۰۰ بایت) بیشتر است.") from None
            raise HTTPException(422, str(exc)) from None
        except (ApiError, TransportError, RuntimeError):
            if rows is not None:
                rows.close()
            raise HTTPException(409, "دریافت یا بررسی قرارداد نسخه‌دار انجام نشد.") from None
        missing_fields = (data_gateway.contract_missing_fields(dataset_id, mapping)
                          if dataset_id and not selected else [])
        return {"draft_id": draft_id, "columns": columns, "row_count": len(rows),
                "sample": rows.sample, "source": source, "actual_format": "json",
                "schema_discovery": schema_discovery,
                "inference_status": "contract_selected" if selected else inference["status"], "dataset_type": dataset_id,
                 "classification": contract.get("classification") if contract is not None else inference.get("classification"),
                 "destination_alias": (contract["storage"]["alias"] if contract is not None
                                      else data_gateway.SUPPORTED_DATASETS.get(dataset_id) if dataset_id is not None else None),
                "contract_version": request.contract_version if selected else None,
                "contract_digest": request.contract_digest if selected else None,
                "semantic_mapping_available": not selected and inference["status"] == "detected" and dataset_id in data_gateway.SEMANTIC_MAPPING_DATASETS,
                "mapping": mapping, "missing_fields": missing_fields,
                "conflicting_fields": inference.get("conflicting_fields", []),
                "diagnostics": inference.get("diagnostics", []), "extraction_errors": []}

    @app.post("/api/gateway/contracts/drafts")
    def gateway_contract_draft(request: DynamicContractDraftRequest, http_request: Request):
        owner = intake_owner(http_request)
        from tools.dataset_registry import register_dynamic_dataset_draft
        from tools.dynamic_dataset_contract import validate_dataset_contract
        try:
            contract = validate_dataset_contract(request.contract)
            if not contract["dataset_id"].startswith("nexusops_di7_"):
                raise ValueError("Only dedicated DI.7 dataset contracts can be registered here.")
            with client_factory() as client:
                result = register_dynamic_dataset_draft(contract, submitted_by=owner, client=client)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except (ApiError, TransportError, RuntimeError):
            raise HTTPException(409, "Dataset contract registration failed.") from None
        return {key: result.get(key) for key in ("dataset_id", "contract_version", "contract_digest", "status", "idempotent")}

    @app.post("/api/gateway/contracts/approve")
    def gateway_contract_approve(request: DynamicContractApprovalRequest, http_request: Request):
        owner = intake_owner(http_request)
        from tools.dataset_registry import approve_dynamic_dataset_contract
        try:
            with client_factory() as client:
                result = approve_dynamic_dataset_contract(
                    request.dataset_id, request.contract_version,
                    expected_digest=request.contract_digest, approved_by=owner, client=client,
                )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        except (ApiError, TransportError, RuntimeError):
            raise HTTPException(409, "Dataset contract approval failed.") from None
        return {key: result.get(key) for key in ("dataset_id", "contract_version", "contract_digest", "status", "idempotent")}

    @app.post("/api/gateway/semantic-mapping")
    async def gateway_semantic_mapping(request: GatewaySemanticMappingRequest, http_request: Request):
        owner = intake_owner(http_request)
        draft = gateway_drafts.get(request.draft_id, owner=owner)
        if not draft.get("gateway"):
            raise HTTPException(422, "این ورودی از مسیر دریافت قراردادمحور نیامده است.")
        inference = draft.get("inference", {})
        dataset_id = inference.get("dataset_type")
        if inference.get("status") != "detected" or dataset_id not in data_gateway.SEMANTIC_MAPPING_DATASETS:
            raise HTTPException(409, "برای این ورودی قرارداد ثبت‌شدهٔ یکتا تشخیص داده نشده است.")
        discovery = draft.get("schema_discovery")
        physical_schema = discovery.get("physical_schema") if isinstance(discovery, dict) else None
        if not isinstance(physical_schema, dict) or not physical_schema.get("complete"):
            raise HTTPException(409, "کشف ساختار کامل نیست؛ پیشنهاد معنایی در دسترس نیست.")
        try:
            report = await run_in_threadpool(
                data_gateway.analyze_intake_semantics,
                discovery,
                dataset_id,
                source_name="user supplied source",
            )
        except (ValueError, KeyError) as exc:
            raise HTTPException(422, str(exc)) from None
        draft["semantic_mapping_report"] = report
        return report

    @app.post("/api/gateway/review")
    @orchestrate_intake
    def gateway_review(request: GatewayReviewRequest, http_request: Request):
        owner = intake_owner(http_request)
        draft = gateway_drafts.get(request.draft_id, owner=owner)
        if not draft.get("gateway"):
            raise HTTPException(422, "این ورودی از مسیر دریافت قراردادمحور نیامده است.")
        selection = (request.dataset_id, request.contract_version, request.contract_digest)
        if any(selection):
            if (not all(selection) or selection != draft.get("contract_selection")
                    or (request.field_mapping and request.field_mapping != draft.get("mapping"))
                    or draft.get("extraction_errors") or draft.get("posting_stage")):
                raise HTTPException(422, "بازبینی نسخه‌دار باید از قرارداد و نگاشت ثبت‌شده هنگام دریافت استفاده کند.")
            try:
                with client_factory() as client:
                    result = data_gateway.review_versioned_records(
                        client, draft["rows"], selection, draft["source"], request.collection_batch,
                        datetime.now().astimezone().isoformat(),
                        field_mapping=draft.get("mapping"),
                    )
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
            except (ApiError, TransportError, RuntimeError):
                raise HTTPException(409, "بررسی قرارداد نسخه‌دار انجام نشد.") from None
            result["artifact_digest"] = data_gateway.review_artifact_digest(result)
            review_id = gateway_reviews.put((request.dataset_id, result), owner=owner)
            return {"review_id": review_id, **{k: v for k, v in result.items() if k != "records"}}
        inference = draft["inference"]
        if inference.get("status") != "detected":
            return {"status": inference.get("status"), "dataset_type": None,
                    "destination_alias": None, "row_count": len(draft["rows"]),
                    "mapping": draft.get("mapping", {}), "errors": [],
                    "diagnostics": inference.get("diagnostics", []),
                    "extraction_errors": draft.get("extraction_errors", []),
                    "publication_blocked": "Dataset contract is not uniquely established from parsed content."}
        if draft.get("extraction_errors"):
            return {"status": "failed", "dataset_type": inference["dataset_type"],
                    "destination_alias": data_gateway.SUPPORTED_DATASETS.get(inference["dataset_type"]),
                    "row_count": len(draft["rows"]), "mapping": draft["mapping"],
                    "error_count": len(draft["extraction_errors"]), "errors": [],
                    "extraction_errors": draft["extraction_errors"],
                    "publication_blocked": "PDF template extraction was incomplete."}
        dataset_id = inference["dataset_type"]
        classification = inference.get("classification") or "real"
        mapping = draft["mapping"]
        if request.field_mapping is not None:
            try:
                mapping = data_gateway.merge_semantic_mapping(
                    mapping, request.field_mapping,
                    draft.get("semantic_mapping_report"), dataset_id=dataset_id,
                )
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from None
        if data_gateway.contract_missing_fields(dataset_id, mapping):
            missing = data_gateway.contract_missing_fields(dataset_id, mapping)
            return {"status": "failed", "dataset_type": dataset_id,
                    "destination_alias": data_gateway.SUPPORTED_DATASETS[dataset_id],
                    "row_count": len(draft["rows"]), "mapping": mapping,
                    "missing_fields": missing,
                    "errors": [{"code": "MISSING_CONTRACT_FIELDS", "fields": missing}],
                    "publication_blocked": "Required registered fields are not present in the parsed source."}
        try:
            if draft.get("posting_stage") is not None:
                document = draft["posting_stage"].review(
                    dataset_id, "Persian UI intake", collection_batch=request.collection_batch,
                )
                result = {"status": "ready_for_review", "dataset_type": dataset_id,
                          "classification": "synthetic", "destination_alias": dataset_id,
                          "backing_index": None, "source": draft["source"],
                          "mapping": mapping, "row_count": draft["posting_stage"].count,
                          "collection_batch": request.collection_batch,
                          "retrieved_at": datetime.now().astimezone().isoformat(),
                          "sample": draft["posting_stage"].sample,
                          "errors": [], "error_count": 0,
                          "posting_document": document}
            else:
                result = data_gateway.review_records(
                    draft["rows"], dataset_id=dataset_id,
                    field_mapping=mapping, source=draft["source"],
                    collection_batch=request.collection_batch, classification=classification,
                    columns=draft["columns"],
                )
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        result["actual_format"] = draft["actual_format"]
        result["extraction_errors"] = draft.get("extraction_errors", [])
        result["retrieved_at"] = datetime.now().astimezone().isoformat()
        if result["status"] == "contract_validated_blocked":
            try:
                with client_factory() as client:
                    result["backing_index"] = data_gateway.resolve_backing_index(client, result["destination_alias"])
            except Exception:
                result["backing_index"] = None
            return {key: value for key, value in result.items() if key != "records"}
        if result["status"] != "ready_for_review":
            return {key: value for key, value in result.items() if key not in {"records", "posting_document"}}
        if result["status"] == "ready_for_review" and dataset_id == "course_skill_evidence":
            try:
                with client_factory() as client:
                    reference_report = data_gateway.reference_report(client, result)
            except (ApiError, TransportError, OSError, ValueError):
                raise HTTPException(502, "بررسی کلیدهای مرجع از کاتالوگ ملی انجام نشد؛ انتشار متوقف شد.") from None
            if reference_report["error_count"]:
                result["status"] = "failed"
                result["errors"] = reference_report["errors"]
                result["error_count"] = reference_report["error_count"]
                result["errors_truncated"] = reference_report["errors_truncated"]
                close = getattr(result["records"], "close", None)
                if callable(close):
                    close()
                result["records"] = []
                return {key: value for key, value in result.items() if key != "records"}
        if result.get("error_count"):
            return {key: value for key, value in result.items() if key not in {"records", "posting_document"}}
        try:
            with client_factory() as client:
                result["backing_index"] = data_gateway.resolve_backing_index(client, result["destination_alias"])
        except Exception:
            result["backing_index"] = None
        result["artifact_digest"] = data_gateway.review_artifact_digest(result)
        review_id = gateway_reviews.put((dataset_id, result), owner=owner)
        return {"review_id": review_id, **{key: value for key, value in result.items() if key not in {"records", "posting_document"}}}

    def check_automation_receipt(receipt, dataset_id):
        if intake_relay is None:
            return receipt
        from tools.agent.v1_mcp_access import MCPAnalyticalAccess
        from tools.analytical_access import ReadRequest

        access = getattr(v1_conversation_service, "access", None)
        if not isinstance(access, MCPAnalyticalAccess):
            return {**receipt, "mcp_verification": {"status": "unavailable"}}
        read = access.execute(ReadRequest(dataset=dataset_id, operation="count"))
        count = read.data.get("total_documents")
        expected = receipt.get("verified_record_count")
        verified = (read.status == "success" and read.complete and read.source == receipt.get("alias")
                    and type(expected) is int and type(count) is int and count == expected)
        return {
            **receipt,
            "mcp_verification": {
                "status": "verified" if verified else "unverified",
                "read_status": read.status,
                "trace_id": read.trace_id,
                "count": count,
            },
        }

    @app.post("/api/gateway/publish")
    @orchestrate_intake
    def gateway_publish(request: GatewayApproval, http_request: Request):
        owner = intake_owner(http_request)
        dataset_id, review = gateway_reviews.get(request.review_id, owner=owner)
        if intake_relay is not None:
            allowed_aliases = {
                alias.strip() for alias in os.getenv("NEXUSOPS_INTAKE_AUTOMATION_ALIASES", "").split(",")
                if alias.strip()
            }
            destination = review.get("destination_alias") or dataset_id
            if destination not in allowed_aliases:
                raise HTTPException(403, "Destination is outside the intake automation scope.")
        try:
            current_digest = data_gateway.review_artifact_digest(review)
        except (ValueError, RuntimeError, OSError, TypeError) as exc:
            raise HTTPException(409, "Reviewed artifact is no longer valid; review again.") from exc
        if not (hmac.compare_digest(request.artifact_digest, review["artifact_digest"])
                and hmac.compare_digest(current_digest, review["artifact_digest"])):
            raise HTTPException(409, "Approval artifact does not match the reviewed content.")
        from tools.persian_ui.publication_ledger import PublicationInProgress
        try:
            prior_receipt = publication_ledger.claim(owner, current_digest)
        except PublicationInProgress:
            raise HTTPException(409, "این انتشار در حال انجام یا نیازمند بازیابی است.") from None
        if prior_receipt is not None:
            return check_automation_receipt(prior_receipt, dataset_id)
        try:
            with client_factory() as client:
                if review.get("posting_document"):
                    document = review["posting_document"]
                    synthetic_postings.publish_postings(client, dataset_id, document)
                    alias = dataset_id
                    targets = client.indices.get_alias(name=alias)
                    targets = getattr(targets, "body", targets)
                    if len(targets) != 1:
                        raise RuntimeError("Synthetic market alias must resolve to one backing index.")
                    backing = next(iter(targets))
                    count_result = client.count(index=alias)
                    count_result = getattr(count_result, "body", count_result)
                    if int(count_result.get("count", -1)) != review["row_count"]:
                        raise RuntimeError("Synthetic market alias readback count failed.")
                    from itertools import islice
                    iterator = iter(document["data"]["stage"].records())
                    while batch := list(islice(iterator, 200)):
                        expected = {synthetic_postings._document_id(row): row for row in batch}
                        response = client.mget(index=alias, ids=list(expected))
                        response = getattr(response, "body", response)
                        docs = response.get("docs", [])
                        if (len(docs) != len(expected) or any(
                            not doc.get("found") or doc.get("_index") != backing
                            or doc.get("_source") != expected.get(doc.get("_id"))
                            for doc in docs
                        )):
                            raise RuntimeError("Synthetic market alias record readback failed.")
                    receipt = {"status": "published", "source_file": review["source"].get("name"),
                               "source_sha256": review["source"].get("sha256"),
                               "dataset_type": dataset_id, "classification": "synthetic",
                               "alias": alias, "backing_index": backing,
                               "verified_record_count": review["row_count"]}
                else:
                    if dataset_id == "course_skill_evidence":
                        reference_report = data_gateway.reference_report(client, review)
                        if reference_report["error_count"]:
                            raise HTTPException(409, "کلیدهای مرجع تغییر کرده‌اند؛ بازبینی دوباره لازم است.")
                    def persist_candidate(intent):
                        publication_ledger.record_candidate(owner, current_digest, {
                            **intent, "dataset_id": dataset_id,
                        })
                    receipt = data_gateway.publish_review(
                        client, review, on_candidate_ready=persist_candidate
                    )
            receipt["artifact_digest"] = current_digest
            publication_ledger.complete(owner, current_digest, receipt)
        except (ApiError, TransportError, RuntimeError, OSError, ValueError) as exc:
            raise HTTPException(502, f"انتشار تأیید نشد: {str(exc)[:240]}") from None
        return check_automation_receipt(receipt, dataset_id)

    @app.post("/api/gateway/recover")
    def gateway_recover(request: GatewayRecoveryRequest, http_request: Request):
        owner = intake_owner(http_request)
        intent = publication_ledger.pending(owner, request.artifact_digest)
        if intent is None or intent["state"] != "publishing":
            raise HTTPException(404, "Pending publication intent was not found.")
        if not intent["alias"] or not intent["candidate_index"] or intent["expected_count"] is None:
            raise HTTPException(409, "Publication stopped before a recoverable candidate was recorded.")
        try:
            with client_factory() as client:
                targets = client.indices.get_alias(name=intent["alias"])
                targets = getattr(targets, "body", targets)
                if len(targets) != 1 or next(iter(targets)) != intent["candidate_index"]:
                    raise HTTPException(409, "Alias does not point to the recorded candidate; manual reconciliation is required.")
                backing = next(iter(targets))
                count = client.count(index=backing)
                count = getattr(count, "body", count)
                if int(count.get("count", -1)) != intent["expected_count"]:
                    raise HTTPException(409, "Candidate count differs from the recorded publication intent.")
        except (ApiError, TransportError, OSError, ValueError) as exc:
            raise HTTPException(502, f"Recovery verification failed: {str(exc)[:200]}") from None
        receipt = {
            "status": "published", "dataset_type": intent["dataset_id"],
            "alias": intent["alias"], "backing_index": backing,
            "verified_record_count": intent["incoming_count"],
            "artifact_digest": request.artifact_digest, "recovered": True,
        }
        publication_ledger.complete(owner, request.artifact_digest, receipt)
        return receipt

    @app.post("/api/publish/recover")
    def legacy_publish_recover(request: LegacyRecoveryRequest, http_request: Request):
        owner = intake_owner(http_request)
        ledger_digest = hashlib.sha256(
            f"legacy-review:{request.review_id}:{request.artifact_digest}".encode("utf-8")
        ).hexdigest()
        intent = publication_ledger.pending(owner, ledger_digest)
        if intent is None or intent["state"] != "publishing":
            raise HTTPException(404, "Pending legacy publication intent was not found.")
        if (not intent["dataset_id"] or not intent["alias"]
                or not intent["candidate_index"] or intent["expected_count"] is None):
            raise HTTPException(409, "Publication stopped before a recoverable write was recorded.")
        try:
            with client_factory() as client:
                if intent["dataset_id"] == synthetic_postings.IRAN_CE_POSTINGS_ID:
                    backing = synthetic_postings._posting_alias_target(client, intent["alias"])
                    if backing != intent["candidate_index"]:
                        raise HTTPException(409, "Alias does not point to the recorded candidate.")
                    count = client.count(index=backing)
                    count = getattr(count, "body", count)
                    if int(count.get("count", -1)) != intent["expected_count"]:
                        raise HTTPException(409, "Candidate count differs from the publication intent.")
                else:
                    if intent["alias"] != datasets.INDEX or intent["candidate_index"] != intent["dataset_id"]:
                        raise HTTPException(409, "Legacy publication intent has an unexpected destination.")
                    stored = client.get(index=datasets.INDEX, id=intent["dataset_id"])
                    stored = getattr(stored, "body", stored)
                    source = stored.get("_source") if isinstance(stored, dict) else None
                    if not isinstance(source, dict):
                        raise HTTPException(409, "Published legacy document is not available for verification.")
                    if not hmac.compare_digest(
                        data_gateway.publication_document_digest(intent["dataset_id"], source),
                        request.artifact_digest,
                    ):
                        raise HTTPException(409, "Stored legacy document does not match the approved artifact.")
                    backing = datasets.INDEX
        except HTTPException:
            raise
        except (ApiError, TransportError, OSError, ValueError, TypeError) as exc:
            raise HTTPException(502, f"Legacy recovery verification failed: {str(exc)[:200]}") from None
        receipt = {
            "status": "published", "dataset_id": intent["dataset_id"],
            "alias": intent["alias"], "backing_index": backing,
            "verified_record_count": intent["incoming_count"],
            "artifact_digest": request.artifact_digest, "recovered": True,
        }
        publication_ledger.complete(owner, ledger_digest, receipt)
        return receipt

    @app.post("/api/review")
    def review_mapping(request: MappingReview, http_request: Request):
        owner = intake_owner(http_request)
        try:
            draft = posting_drafts.get(request.draft_id, owner=owner)
        except HTTPException:
            draft = get_temporary_item(drafts, request.draft_id, owner=owner)
        try:
            if "stage" in draft:
                document = draft["stage"].review(request.dataset_id, request.title)
            elif draft["schema_id"] == synthetic_postings.SCHEMA:
                document = synthetic_postings.review_postings(draft, request.dataset_id, request.title)
            else:
                document = datasets.review(draft, request.dataset_id, request.title,
                                           request.skill_field, request.course_field)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        stage = draft.get("stage")
        if document["schema"] == synthetic_postings.SCHEMA:
            with PUBLICATION_LOCK:
                document["approval_generation"] = posting_generation
                review_id = posting_reviews.put((request.dataset_id, document), owner=owner)
        else:
            review_id = reviews.put((request.dataset_id, document), owner=owner)
        artifact_digest = data_gateway.publication_document_digest(request.dataset_id, document)
        return {"review_id": review_id, "artifact_digest": artifact_digest,
                "row_count": document["row_count"],
                "mapping": document["data"]["mapping"],
                "sample": stage.sample if stage else document["data"]["records"][:5],
                **(stage.totals() if stage else {})}

    @app.post("/api/publish")
    def publish_dataset(request: Approval, http_request: Request):
        nonlocal posting_generation
        owner = intake_owner(http_request)
        try:
            dataset_id, document = posting_reviews.get(request.review_id, owner=owner)
        except HTTPException:
            dataset_id, document = get_temporary_item(reviews, request.review_id, owner=owner)
        try:
            current_digest = data_gateway.publication_document_digest(dataset_id, document)
        except (ValueError, TypeError, OSError) as exc:
            raise HTTPException(409, "بازبینی انتشار دیگر معتبر نیست؛ دوباره بازبینی کن.") from exc
        if not hmac.compare_digest(request.artifact_digest, current_digest):
            raise HTTPException(409, "محتوای تأییدشده با محتوای بازبینی‌شده یکسان نیست.")
        # A digest identifies artifact content, while a legacy review is the
        # idempotency boundary. This lets replaying one approval return its
        # receipt without allowing a separate, superseded review of identical
        # content to bypass the generation check.
        ledger_digest = hashlib.sha256(
            f"legacy-review:{request.review_id}:{current_digest}".encode("utf-8")
        ).hexdigest()
        from tools.persian_ui.publication_ledger import PublicationInProgress
        try:
            prior_receipt = publication_ledger.claim(owner, ledger_digest)
        except PublicationInProgress:
            raise HTTPException(409, "این انتشار در حال انجام یا نیازمند بازیابی است.") from None
        if prior_receipt is not None:
            return prior_receipt
        try:
            with client_factory() as client, PUBLICATION_LOCK:
                if document["schema"] == synthetic_postings.SCHEMA:
                    if document["approval_generation"] != posting_generation:
                        raise HTTPException(409, "A newer publication attempt superseded this review.")
                    def persist_posting_candidate(intent):
                        publication_ledger.record_candidate(owner, ledger_digest, intent)
                    synthetic_postings.publish_postings(
                        client, dataset_id, document,
                        on_candidate_ready=persist_posting_candidate,
                    )
                    posting_generation += 1
                    backing = synthetic_postings._posting_alias_target(client, dataset_id)
                    receipt = {"status": "published", "dataset_id": dataset_id,
                               "alias": dataset_id, "backing_index": backing,
                               "verified_record_count": document["row_count"]}
                else:
                    publication_ledger.record_candidate(owner, ledger_digest, {
                        "dataset_id": dataset_id, "alias": datasets.INDEX,
                        "previous_index": None, "candidate_index": dataset_id,
                        "expected_count": document["row_count"],
                        "incoming_count": document["row_count"],
                    })
                    datasets.publish(client, dataset_id, document)
                    receipt = {"status": "published", "dataset_id": dataset_id,
                               "verified_record_count": document["row_count"]}
            receipt["artifact_digest"] = current_digest
            publication_ledger.complete(owner, ledger_digest, receipt)
            return receipt
        except HTTPException:
            raise
        except ConflictError:
            raise HTTPException(409, "این شناسه قبلاً منتشر شده است. برای نسخهٔ تازه شناسهٔ دیگری انتخاب کنید.") from None
        except (ApiError, TransportError, RuntimeError, OSError, ValueError):
            raise HTTPException(502, "انتشار در Elasticsearch تأیید نشد. وضعیت اتصال و دسترسی را بررسی کنید.") from None

    if v1_conversation_service is not None:
        def history_owner(http_request: Request):
            scheme, _, credential = http_request.headers.get("Authorization", "").partition(" ")
            if scheme.casefold() != "bearer" or not credential:
                raise HTTPException(401, "Authentication required.")
            try:
                return credential, v1_conversation_service.owners.authenticate(credential)
            except PermissionError:
                raise HTTPException(401, "Authentication required.") from None

        def v1_reply_payload(reply):
            turn = reply.turn
            chart = None
            dashboard_id = os.getenv("NEXUSOPS_TOP_SKILLS_DASHBOARD_ID", "")
            if (reply.source_request_id is None and reply.execution and reply.execution.complete
                    and len(reply.execution.steps) == 1
                    and re.fullmatch(r"[a-zA-Z0-9_-]{1,100}", dashboard_id)):
                step = reply.execution.steps[0]
                documents = top_skill_documents(turn.request_id, step.read, keys=step.grouping_keys,
                                                created_at=datetime.now(timezone.utc))
                if documents:
                    operations = []
                    for document in documents:
                        operations.extend(({"create": {"_id": f"{turn.request_id}-{document['rank']}"}}, document))
                    try:
                        with elasticsearch_client() as client:
                            indexed = client.options(request_timeout=10).bulk(
                                index=CHART_RESULTS_INDEX, operations=operations, refresh="wait_for")
                        if not indexed["errors"]:
                            query = quote(f"(query:(language:kuery,query:'request_id: {turn.request_id}'))", safe="")
                            chart = {"title": "۱۰ مهارت برتر", "url":
                                     f"http://127.0.0.1:5601/app/dashboards#/view/{dashboard_id}?embed=true&_a={query}"}
                    except (ApiError, TransportError):
                        ui_logger.warning("v1_chart_result_write_failed")
            evidence = [dict(dataset=step.read.dataset, scope=step.read.scope,
                             classification=step.read.classification, trace_id=step.read.trace_id,
                             count_unit=step.read.count_unit, status=step.read.status,
                             complete=step.read.complete, source=step.read.source,
                             limitations=step.read.limitations,
                             data=step.read.data if step.read.status == "success" else {})
                        for step in reply.execution.steps] if reply.execution else []
            if turn.evidence:
                result = turn.evidence
                evidence.append(dict(dataset=result.dataset, scope=result.scope,
                                     classification=result.classification, trace_id=result.trace_id,
                                     count_unit=result.count_unit, status=result.status,
                                     complete=result.complete, source=result.source,
                                     limitations=result.limitations,
                                     data=result.data if result.status == "success" else {}))
            retrieval_context = None
            if reply.retrieval_context is not None and reply.retrieval_context.data_json:
                retrieval_context = json.loads(reply.retrieval_context.data_json)
                # Keep the public evidence handoff useful to workflow/chat renderers.
                # RetrievalContext is already bounded, alias-verified, and field-filtered;
                # expose only citation metadata here, while retaining the full bounded
                # context separately for audit/debug views.
                sources = retrieval_context.get("sources", {}) if isinstance(retrieval_context, dict) else {}
                for classification in ("real", "synthetic"):
                    summaries = sources.get(classification, []) if isinstance(sources, dict) else []
                    for summary in summaries:
                        if not isinstance(summary, dict) or not isinstance(summary.get("evidence"), list):
                            continue
                        for item in summary["evidence"]:
                            if not isinstance(item, dict) or not isinstance(item.get("evidence_id"), str):
                                continue
                            source_data = item.get("source_data", {})
                            if not isinstance(source_data, dict):
                                source_data = {}
                            evidence.append({
                                "evidence_id": item["evidence_id"],
                                "document_id": item.get("document_id"),
                                "dataset": summary.get("dataset"),
                                "scope": summary.get("scope"),
                                "classification": item.get("classification", classification),
                                "trace_id": retrieval_context.get("trace_id"),
                                "source": source_data.get("source"),
                                "source_document": source_data.get("source_document"),
                                "source_pages": source_data.get("requirements_source_pdf_pages"),
                                "excerpt_metadata": item.get("excerpt_metadata", []),
                            })
            return {"session_id": turn.conversation_id, "request_id": turn.request_id,
                    "status": turn.status, "answer": turn.response,
                    "source_request_id": reply.source_request_id, "evidence": evidence, "chart": chart,
                    "retrieval_context": retrieval_context,
                    "generation_models": list(reply.generation),
                    "diagnostics": list(reply.diagnostics),
                    "model": ({"provider": turn.model_call.provider, "model": turn.model_call.model,
                               "routing_reason": turn.model_call.routing_reason}
                              if turn.model_call and reply.source_request_id is None else None)}

        @app.get("/api/v1/chat/history")
        def list_v1_history(http_request: Request, response: Response):
            response.headers["Cache-Control"] = "no-store"
            _, memory = history_owner(http_request)
            return {"conversations": memory.list_transcripts()}

        @app.post("/api/v1/chat/history/{session_id}")
        def archive_v1_history(session_id: str, http_request: Request, response: Response):
            response.headers["Cache-Control"] = "no-store"
            credential, _ = history_owner(http_request)
            try:
                return v1_conversation_service.archive_transcript(credential, session_id)
            except PermissionError:
                raise HTTPException(403, "Persistent memory is disabled or unavailable.") from None
            except LookupError:
                raise HTTPException(404, "Conversation unavailable.") from None
            except BlockingIOError:
                raise HTTPException(409, "Conversation is busy.") from None
            except ValueError:
                raise HTTPException(422, "No eligible transcript or transcript too large.") from None

        @app.get("/api/v1/chat/history/{session_id}")
        def read_v1_history(session_id: str, http_request: Request, response: Response):
            response.headers["Cache-Control"] = "no-store"
            _, memory = history_owner(http_request)
            result = memory.read_transcript(session_id)
            if result is None:
                raise HTTPException(404, "Conversation unavailable.")
            return result

        @app.delete("/api/v1/chat/history/{session_id}")
        def delete_v1_history(session_id: str, http_request: Request, response: Response):
            response.headers["Cache-Control"] = "no-store"
            _, memory = history_owner(http_request)
            if not memory.forget_transcript(session_id):
                raise HTTPException(404, "Conversation unavailable.")
            return {"deleted": True}

        @app.get("/api/v1/chat/capabilities")
        def chat_v1_capabilities(response: Response):
            response.headers["Cache-Control"] = "no-store"
            return {"available": True, "authentication": "bearer"}

        if v1_n8n_relay is not None:
            @app.post("/api/v1/chat/relay", status_code=204)
            def redeem_v1_relay(body: V1RelayGrant):
                try:
                    v1_n8n_relay.redeem(body.grant)
                except LookupError:
                    raise HTTPException(404, "Staging grant unavailable.") from None
                return Response(status_code=204, headers={"Cache-Control": "no-store"})

        @app.post("/api/v1/chat")
        def chat_v1(request: ChatQuestion, http_request: Request, response: Response):
            response.headers["Cache-Control"] = "no-store"
            authorization = http_request.headers.get("Authorization", "")
            scheme, _, credential = authorization.partition(" ")
            if scheme.casefold() != "bearer" or not credential:
                raise HTTPException(401, "Authentication required.")
            if request.dataset_id:
                raise HTTPException(422, "Select the dataset in the question.")
            from tools.persian_ui.v1_n8n_relay import RelayUnavailable
            service = v1_n8n_relay or v1_conversation_service
            try:
                reply = service.respond(credential, request.question, request.session_id)
            except PermissionError:
                raise HTTPException(401, "Authentication required.") from None
            except RelayUnavailable:
                raise HTTPException(502, "The V1 staging workflow is unavailable.") from None
            except LookupError:
                raise HTTPException(404, "Conversation unavailable.") from None
            except BlockingIOError:
                raise HTTPException(409, "Conversation is busy.") from None
            except OverflowError:
                raise HTTPException(503, "Conversation capacity reached.") from None
            except ValueError:
                raise HTTPException(422, "Invalid conversation request.") from None
            turn = reply.turn
            if turn.rate_limited:
                from math import ceil
                response.status_code = 429
                if turn.retry_after_seconds is not None:
                    response.headers["Retry-After"] = str(ceil(turn.retry_after_seconds))
            return v1_reply_payload(reply)

        @app.post("/api/v1/chat/proposal")
        def chat_v1_proposal(request: V1ProposalHandoff, http_request: Request, response: Response):
            response.headers["Cache-Control"] = "no-store"
            authorization = http_request.headers.get("Authorization", "")
            scheme, _, credential = authorization.partition(" ")
            if scheme.casefold() != "bearer" or not credential:
                raise HTTPException(401, "Authentication required.")
            if len(request.proposal.encode("utf-8")) > 65536:
                raise HTTPException(413, "Proposal exceeds the request budget.")
            if request.question.strip() == "":
                raise HTTPException(422, "Invalid conversation request.")
            try:
                reply = v1_conversation_service.respond_with_proposal(
                    credential, request.question, request.proposal, request.session_id)
            except PermissionError:
                raise HTTPException(401, "Authentication required.") from None
            except LookupError:
                raise HTTPException(404, "Conversation unavailable.") from None
            except BlockingIOError:
                raise HTTPException(409, "Conversation is busy.") from None
            except OverflowError:
                raise HTTPException(503, "Conversation capacity reached.") from None
            except ValueError:
                raise HTTPException(422, "Invalid conversation request.") from None
            return v1_reply_payload(reply)

        @app.post("/api/v1/chat/proposal/recover")
        def chat_v1_proposal_recovery(request: V1FollowupRecovery, http_request: Request,
                                      response: Response):
            """Error-output handoff for deterministic, owner-bound follow-up recovery only."""
            response.headers["Cache-Control"] = "no-store"
            authorization = http_request.headers.get("Authorization", "")
            scheme, _, credential = authorization.partition(" ")
            if scheme.casefold() != "bearer" or not credential:
                raise HTTPException(401, "Authentication required.")
            try:
                reply = v1_conversation_service.recover_explicit_followup(
                    credential, request.question, request.session_id)
            except PermissionError:
                raise HTTPException(401, "Authentication required.") from None
            except LookupError:
                raise HTTPException(404, "Conversation unavailable.") from None
            except BlockingIOError:
                raise HTTPException(409, "Conversation is busy.") from None
            except OverflowError:
                raise HTTPException(503, "Conversation capacity reached.") from None
            except ValueError:
                raise HTTPException(422, "Invalid conversation request.") from None
            return v1_reply_payload(reply)

    @app.post("/api/chat")
    def chat(request: ChatQuestion, http_request: Request):
        question = request.question.strip()
        if not question:
            raise HTTPException(422, "متن سؤال را وارد کنید.")
        if not n8n_url:
            raise HTTPException(503, "مسیر گفت‌وگوی n8n تنظیم نشده است.")
        result = ask_n8n(n8n_url, question, request.dataset_id.strip(), request.session_id.strip())
        evidence = result.get("evidence")
        trace = result.get("trace_id") or (evidence.get("trace_id") if isinstance(evidence, dict) else None)
        ui_logger.info("UI chat completed", extra={
            "request_id": http_request.state.request_id,
            "trace_id": trace if isinstance(trace, str) and re.fullmatch(r"[A-Za-z0-9._:-]{1,128}", trace) else None,
        })
        return result

    return app


def create_v1_app():
    """Compose the authenticated V1 route using existing application state."""
    from tools.agent.conversation_service import ConversationService
    from tools.agent.llm_settings import load_v1_settings, load_v1_fallback_settings
    from tools.agent.model_quota import QuotaSchedule
    from tools.analytical_access import AnalyticalAccess
    from tools.conversation_memory import ConversationOwners

    state_setting = os.getenv("NEXUSOPS_UI_STATE_FILE")
    quota_setting = os.getenv("NEXUSOPS_V1_QUOTA_CHECKPOINT")
    if not state_setting or not Path(state_setting).is_file() or not quota_setting:
        raise ValueError("Configure existing UI state and the scoped V1 quota checkpoint before enabling V1.")
    settings = load_v1_settings()
    reasoning_settings = load_v1_settings("reasoning")
    quota = QuotaSchedule(Path(quota_setting))
    owners = ConversationOwners(Path(state_setting))
    mcp_endpoint = os.getenv("NEXUSOPS_V1_MCP_URL")
    if mcp_endpoint:
        from tools.agent.v1_mcp_access import MCPAnalyticalAccess, load_v1_mcp_service_token
        service_token = load_v1_mcp_service_token()
        if not service_token:
            raise ValueError("Configure the dedicated V1 MCP service-token secret before enabling MCP access.")
        access = MCPAnalyticalAccess(mcp_endpoint, service_token,
                                     ca_file=os.getenv("NEXUSOPS_V1_MCP_CA_FILE"))
    else:
        access = AnalyticalAccess()
    @asynccontextmanager
    async def lifespan(_app):
        try:
            yield
        finally:
            access.close()

    try:
        gateway = build_v1_model_gateway(settings, quota=quota,
                                         fallback_settings=load_v1_fallback_settings())
        analysis_gateway = build_v1_model_gateway(
            reasoning_settings, quota=quota,
            fallback_settings=load_v1_fallback_settings("reasoning"))
        service = ConversationService(owners, access=access, gateway=gateway,
                                      analysis_gateway=analysis_gateway)
        relay = None
        if relay_url := os.getenv("NEXUSOPS_V1_N8N_RENDEZVOUS_URL"):
            from tools.persian_ui.v1_n8n_relay import V1N8NRelay
            if not mcp_endpoint:
                raise ValueError("Configure V1 MCP before enabling the n8n rendezvous.")
            relay = V1N8NRelay(service, relay_url)
        adapter_token = _load_v1_n8n_model_adapter_token()
        app = create_app(v1_conversation_service=service, v1_n8n_relay=relay,
                         v1_model_gateway=service.gateway,
                         v1_model_adapter_token=adapter_token or None, lifespan=lifespan)
    except Exception:
        access.close()
        raise
    return app


def _load_v1_n8n_model_adapter_token(environ=None):
    """Load the dedicated adapter token from a protected mounted file or legacy env."""
    from tools.persian_ui.v1_n8n_model_gateway import _validate_token

    values = os.environ if environ is None else environ
    inline = values.get("NEXUSOPS_V1_N8N_MODEL_ADAPTER_TOKEN", "").strip()
    file_name = values.get("NEXUSOPS_V1_N8N_MODEL_ADAPTER_TOKEN_FILE", "").strip()
    if inline and file_name:
        raise RuntimeError("Configure only one V1 n8n model adapter token source.")
    if not file_name:
        if not inline:
            return None
        try:
            _validate_token(inline)
        except ValueError:
            raise RuntimeError("The V1 n8n model adapter token is invalid.") from None
        return inline

    path = Path(file_name)
    try:
        if path.is_symlink() or not path.is_file():
            raise OSError("not a regular secret file")
        secret = path.read_bytes()
    except OSError:
        raise RuntimeError("The V1 n8n model adapter secret file is unavailable.") from None
    if not secret or len(secret) > 4096:
        raise RuntimeError("The V1 n8n model adapter secret file is invalid.")
    try:
        token = secret.decode("ascii")
        _validate_token(token)
    except (UnicodeDecodeError, ValueError):
        raise RuntimeError("The V1 n8n model adapter secret file is invalid.") from None
    return token


def build_v1_model_gateway(settings=None, *, task="understanding", quota=None, fallback_settings=None):
    """Build one task's existing quota-governed primary/fallback gateway."""
    from tools.agent.llm_settings import load_v1_settings, load_v1_fallback_settings
    from tools.conversation_gateway import ModelGateway

    settings = settings or load_v1_settings(task)
    catalog_mode = os.getenv("NEXUSOPS_V1_CATALOG_MODE", "dynamic").strip()
    if catalog_mode not in {"static", "dynamic"}:
        raise ValueError("Configure V1 catalog mode as static or dynamic.")
    include_dynamic_catalog = catalog_mode == "dynamic"
    primary = ModelGateway(settings, quota=quota, include_dynamic_catalog=include_dynamic_catalog)
    if settings.provider != "groq":
        return primary
    from tools.agent.model_failover import HybridModelGateway
    fallback = ModelGateway(fallback_settings or load_v1_fallback_settings(task),
                            include_dynamic_catalog=include_dynamic_catalog)
    return HybridModelGateway(primary, fallback)
