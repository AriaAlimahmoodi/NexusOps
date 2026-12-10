"""Local Persian UI for existing and newly published datasets."""
import logging
import os
import re
import time
from urllib.parse import urlsplit
from pathlib import Path
from threading import BoundedSemaphore, Lock, Timer
from tempfile import TemporaryFile
from collections import OrderedDict
import csv
import hashlib
from time import monotonic
from starlette.concurrency import run_in_threadpool
from typing import Literal
from uuid import uuid4

import httpx
from elasticsearch import ApiError, ConflictError, NotFoundError
from elastic_transport import TransportError
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.middleware.trustedhost import TrustedHostMiddleware

from elasticsearch.helpers import scan

from tools.computational_engine.skill_ids import canonical
from tools.dataset_registry import get_dataset_index
from tools.computational_engine.service import answer, uses_local_evidence
from tools.persian_ui import datasets, education_chat, market_chat, posting_stage, student_outcomes_chat, synthetic_postings
from tools.persian_ui.temporary_items import TemporaryItems
from tools.runtime.runtime_logging import configure_component_logging, resolve_request_id

STATIC = Path(__file__).with_name("static")
ui_logger = configure_component_logging("nexusops.ui")
PUBLICATION_LOCK = Lock()
POSTING_UPLOADS = BoundedSemaphore(2)
COURSE_SKILL_QUESTION = re.compile(
    r"کدام\s+درس[\s‌-]*ها(?:یی?)?\s+(?P<skill>.+?)\s+(?:را\s+)?"
    r"(?:آموزش\s+می[\s‌-]*دهند|تدریس\s+می[\s‌-]*کنند)\s*[؟?]?"
)


IntakeSchema = Literal[datasets.SCHEMA, synthetic_postings.SCHEMA]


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
    approved: Literal[True]


class ChatQuestion(BaseModel):
    question: str = Field(min_length=1, max_length=1000)
    dataset_id: str = Field(default="", max_length=64)


def get_temporary_item(store, key):
    try:
        return store.get(key)
    except KeyError:
        raise HTTPException(404, "بازبینی موقت منقضی شده است. داده را دوباره دریافت کنید.") from None


class PostingItems:
    def __init__(self):
        self.items = OrderedDict()
        self.lock = Lock()

    def _expire(self, key):
        with self.lock:
            self._remove(key)

    def _remove(self, key):
        entry = self.items.pop(key, None)
        if entry:
            entry[2].cancel()

    def put(self, item):
        key = uuid4().hex
        timer = Timer(1800, self._expire, args=(key,))
        timer.daemon = True
        with self.lock:
            self.items[key] = (monotonic() + 1800, item, timer)
            while len(self.items) > 8:
                self._remove(next(iter(self.items)))
            timer.start()
        return key

    def get(self, key, *, consume=False):
        with self.lock:
            expiry, value, _ = self.items.get(key, (0, None, None))
            if expiry <= monotonic():
                self._remove(key)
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
        skill = COURSE_SKILL_QUESTION.fullmatch(question)["skill"]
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


def ask_n8n(url, question):
    session_id = uuid4().hex
    loopback = urlsplit(url).hostname in {"localhost", "127.0.0.1", "::1"}
    try:
        response = httpx.post(url, json={
            "action": "sendMessage", "chatInput": question, "sessionId": session_id,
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
    return {"answer": output, "evidence": {
        "n8n_session_id": session_id, "trace_id": payload.get("traceId"),
        "successful_results": payload.get("successfulResults"),
        "failed_results": payload.get("failedResults"),
        **(payload["evidence"] if isinstance(payload.get("evidence"), dict) else {}),
    }}


def create_app(client_factory=elasticsearch_client):
    n8n_url = os.getenv("NEXUSOPS_N8N_CHAT_URL", "").strip()
    if n8n_url:
        endpoint = urlsplit(n8n_url)
        if (endpoint.scheme not in {"http", "https"} or not endpoint.hostname
                or endpoint.username or endpoint.password or endpoint.fragment
                or not endpoint.path.startswith("/webhook/") or not endpoint.path.endswith("/chat")):
            raise ValueError("NEXUSOPS_N8N_CHAT_URL must be a Production chat URL.")
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["localhost", "127.0.0.1", "[::1]", "testserver"])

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
    state_file = Path(os.getenv("NEXUSOPS_UI_STATE_FILE") or (
        Path.home() / ".nexusops" / "persian-ui-state.sqlite3"
    )).expanduser().resolve()
    drafts = TemporaryItems(state_file, "draft")
    reviews = TemporaryItems(state_file, "review")

    posting_drafts = PostingItems()
    posting_reviews = PostingItems()
    posting_generation = 0

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    def save_draft(data, kind, records_path, source, schema_id):
        try:
            draft = datasets.intake(data, kind, records_path=records_path, source=source)
            draft["schema_id"] = schema_id
            if schema_id == synthetic_postings.SCHEMA:
                reviewed = synthetic_postings.review_postings(
                    draft, synthetic_postings.IRAN_CE_POSTINGS_ID, "Preview"
                )
                draft["rows"] = reviewed["data"]["records"]
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return {"draft_id": drafts.put(draft), "columns": draft["columns"], "row_count": len(draft["rows"]),
                "sample": draft["rows"][:3], "source": draft["source"]}

    @app.post("/api/intake/file")
    async def intake_file(request: Request, kind: Literal["csv", "json"], records_path: str = "", filename: str = "",
                          schema_id: IntakeSchema = datasets.SCHEMA):
        if request.headers.get("content-type") != "application/octet-stream":
            raise HTTPException(415, "فایل را از بخش دریافت داده انتخاب کنید.")
        if schema_id == synthetic_postings.SCHEMA and kind == "csv":
            if not POSTING_UPLOADS.acquire(blocking=False):
                raise HTTPException(429, "Posting upload capacity is busy.")
            try:
                with TemporaryFile(mode="w+b") as raw:
                    total = 0
                    digest = hashlib.sha256()
                    async for chunk in request.stream():
                        total += len(chunk)
                        if total > posting_stage.MAX_BYTES:
                            raise HTTPException(413, "Synthetic posting CSV exceeds 128 MiB.")
                        raw.write(chunk)
                        digest.update(chunk)
                    raw.seek(0)
                    source = {"kind": "csv", "name": filename.replace(chr(92), "/").rsplit("/", 1)[-1][:200],
                              "sha256": digest.hexdigest()}
                    stage = await run_in_threadpool(posting_stage.PostingStage.parse, raw, source)
            except (ValueError, csv.Error) as exc:
                raise HTTPException(422, str(exc)) from None
            finally:
                POSTING_UPLOADS.release()
            draft = {"schema_id": schema_id, "stage": stage}
            return {"draft_id": posting_drafts.put(draft), "columns": stage.columns, "row_count": stage.count,
                    "sample": stage.sample[:3], "source": stage.source, **stage.totals()}
        payload = bytearray()
        async for chunk in request.stream():
            payload.extend(chunk)
            if len(payload) > datasets.MAX_BYTES:
                raise HTTPException(413, "فایل از ۲ مگابایت بیشتر است.")
        return save_draft(payload, kind, records_path[:200], filename.replace("\\", "/").rsplit("/", 1)[-1][:200], schema_id)

    @app.post("/api/intake/source")
    def intake_source(request: ApiSource):
        try:
            payload, host = datasets.fetch_api(request.url)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from None
        return save_draft(payload, "api", request.records_path, host, request.schema_id)

    @app.post("/api/review")
    def review_mapping(request: MappingReview):
        try:
            draft = posting_drafts.get(request.draft_id)
        except HTTPException:
            draft = get_temporary_item(drafts, request.draft_id)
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
                review_id = posting_reviews.put((request.dataset_id, document))
        else:
            review_id = reviews.put((request.dataset_id, document))
        return {"review_id": review_id, "row_count": document["row_count"],
                "mapping": document["data"]["mapping"],
                "sample": stage.sample if stage else document["data"]["records"][:5],
                **(stage.totals() if stage else {})}

    @app.post("/api/publish")
    def publish_dataset(request: Approval):
        nonlocal posting_generation
        try:
            dataset_id, document = posting_reviews.get(request.review_id)
        except HTTPException:
            dataset_id, document = get_temporary_item(reviews, request.review_id)
        try:
            with client_factory() as client, PUBLICATION_LOCK:
                if document["schema"] == synthetic_postings.SCHEMA:
                    if document["approval_generation"] != posting_generation:
                        raise HTTPException(409, "A newer publication attempt superseded this review.")
                    posting_reviews.get(request.review_id, consume=True)
                    posting_generation += 1
                    synthetic_postings.publish_postings(client, dataset_id, document)
                    return {"dataset_id": dataset_id, "row_count": document["row_count"]}
                datasets.publish(client, dataset_id, document)
        except ConflictError:
            raise HTTPException(409, "این شناسه قبلاً منتشر شده است. برای نسخهٔ تازه شناسهٔ دیگری انتخاب کنید.") from None
        except (ApiError, TransportError, RuntimeError, OSError, ValueError):
            raise HTTPException(502, "انتشار در Elasticsearch تأیید نشد. وضعیت اتصال و دسترسی را بررسی کنید.") from None
        return {"dataset_id": dataset_id, "row_count": document["row_count"]}

    @app.post("/api/chat")
    def chat(request: ChatQuestion, http_request: Request):
        question = request.question.strip()
        if not question:
            raise HTTPException(422, "متن سؤال را وارد کنید.")
        request_id = getattr(http_request.state, "request_id", None)
        try:
            if request.dataset_id:
                with client_factory() as client:
                    if request.dataset_id == synthetic_postings.IRAN_CE_POSTINGS_ID:
                        return synthetic_postings.answer_selected(client, question)
                    if request.dataset_id == student_outcomes_chat.DATASET_ID:
                        return student_outcomes_chat.answer_selected(client, question)
                    return datasets.answer_dataset(client, request.dataset_id, question)
            if student_outcomes_chat.select_outcomes(question):
                with client_factory() as client:
                    return student_outcomes_chat.answer_selected(client, question)
            if education_chat.select_education(question):
                with client_factory() as client:
                    return education_chat.answer_education(client, question)
            market_selection = market_chat.select_market(question)
            if market_selection:
                with client_factory() as client:
                    if market_selection == "jobvision_python_count":
                        return market_chat.answer_jobvision_python(client)
                    return market_chat.answer_scenario(client, question)
            if n8n_url:
                result = ask_n8n(n8n_url, question)
                evidence = result.get("evidence") if isinstance(result, dict) else {}
                ui_logger.info(
                    "UI chat completed",
                    extra={
                        "request_id": request_id,
                        "trace_id": evidence.get("trace_id") if isinstance(evidence, dict) else None,
                    },
                )
                return result
            if is_course_discovery(question):
                with client_factory() as client:
                    return discover_courses(client, question)
            if uses_local_evidence(question):
                result = answer(None, question)
            else:
                with client_factory() as client:
                    result = answer(client, question)
        except NotFoundError:
            raise HTTPException(404, "دیتاست منتشرشده با این شناسه پیدا نشد.") from None
        except ValueError:
            return {"answer": "برای این سؤال شواهد کافی در مسیر انتخاب‌شده پیدا نشد. برای داده‌های قبلی، سؤال پایلوت FPGA را امتحان کنید."}
        except (ApiError, TransportError):
            raise HTTPException(502, "خواندن داده از Elasticsearch ممکن نشد.") from None
        if result.get("status") == "unavailable" and isinstance(result.get("answer"), str):
            return {"answer": result["answer"], "evidence": result}
        if "published_fpga" in result:
            summary = result["published_fpga"]["answer_markdown"]
        else:
            summary = "شواهد بازیابی شد. جزئیات را در بخش داده‌های پاسخ ببینید."
        return {"answer": summary, "evidence": result}

    return app
