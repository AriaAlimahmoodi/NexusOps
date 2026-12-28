import logging

from fastapi.testclient import TestClient

import tools.persian_ui.app as ui


class RecordCapture(logging.Handler):
    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


def test_ui_response_and_log_correlate_request_id_with_n8n_trace(monkeypatch, tmp_path):
    request_id = "obs-ui-acceptance-001"
    trace_id = "nx-12001"
    monkeypatch.setenv(
        "NEXUSOPS_N8N_CHAT_URL",
        "http://localhost:5678/webhook/test/chat",
    )
    monkeypatch.setenv("NEXUSOPS_UI_STATE_FILE", str(tmp_path / "state.sqlite3"))
    monkeypatch.setattr(
        ui,
        "ask_n8n",
        lambda url, question, dataset_id, session_id: {
            "answer": "accepted",
            "evidence": {"trace_id": trace_id},
        },
    )

    logger = logging.getLogger("nexusops.ui")
    capture = RecordCapture()
    logger.addHandler(capture)
    try:
        with TestClient(ui.create_app(lambda: None)) as client:
            response = client.post(
                "/api/chat",
                json={"question": "تعداد فارغ‌التحصیلان؟"},
                headers={"X-Request-ID": request_id},
            )
    finally:
        logger.removeHandler(capture)

    assert response.status_code == 200
    assert response.headers["X-Request-ID"] == request_id
    assert response.json()["evidence"]["trace_id"] == trace_id

    chat_record = next(
        record for record in capture.records
        if record.getMessage() == "UI chat completed"
    )
    assert chat_record.request_id == request_id
    assert chat_record.trace_id == trace_id

    request_record = next(
        record for record in capture.records
        if record.getMessage() == "UI request completed"
        and record.http_path == "/api/chat"
    )
    assert request_record.request_id == request_id
    assert request_record.http_status == 200
    assert request_record.duration_ms >= 0
