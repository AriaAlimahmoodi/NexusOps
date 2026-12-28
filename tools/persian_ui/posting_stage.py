"""Bounded disk staging for synthetic posting CSV uploads."""
import csv
import hashlib
import io
import json
from collections import Counter
from tempfile import TemporaryFile
from threading import BoundedSemaphore, Lock
from weakref import finalize

from tools.adapters.base import MAX_SOURCE_BYTES
from tools.dataset_registry import canonical_mapping
from tools.persian_ui.synthetic_postings import IRAN_CE_POSTINGS_ID, SCHEMA, validated_postings
from tools.persian_ui.temporary_storage import reserve as reserve_temporary, release as release_temporary

MAX_BYTES = MAX_SOURCE_BYTES
_SLOTS = BoundedSemaphore(4)


class PostingStage:
    def __init__(self):
        if not _SLOTS.acquire(blocking=False):
            raise ValueError("Posting staging is full. Try again after a draft expires.")
        try:
            self._file = TemporaryFile(mode="w+b")
        except BaseException:
            _SLOTS.release()
            raise
        self._budget_state = {"bytes": 0}
        self._cleanup = finalize(self, self._close, self._file, self._budget_state)
        self._lock = Lock()
        self.sample = []
        self.years = Counter()
        self.job_fields = Counter()
        self.count = 0
        self.collection_batch = None
        self.mixed_collection_batches = False

    @staticmethod
    def _close(file, budget_state):
        try:
            file.close()
        finally:
            release_temporary(budget_state["bytes"])
            budget_state["bytes"] = 0
            _SLOTS.release()

    @classmethod
    def parse(cls, raw, source):
        stage = cls()
        try:
            stage._parse(raw, source)
            return stage
        except BaseException:
            stage._cleanup()
            raise

    def _parse(self, raw, source):
        fields = set(canonical_mapping(IRAN_CE_POSTINGS_ID)["properties"])
        self.columns = sorted(fields)
        self.source = source
        with io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            fieldnames = reader.fieldnames or []
            if set(fieldnames) != fields or len(fieldnames) != len(fields):
                raise ValueError("Expected 18 unique synthetic posting columns.")
            self._spool(validated_postings(reader, fields))

    @classmethod
    def from_records(cls, records, source, *, columns=None):
        stage = cls()
        try:
            fields = set(canonical_mapping(IRAN_CE_POSTINGS_ID)["properties"])
            observed_columns = set(columns or getattr(records, "columns", ()))
            if not observed_columns and hasattr(records, "sample") and records.sample:
                observed_columns = set(records.sample[0])
            if observed_columns != fields:
                raise ValueError("Expected the registered 18-field synthetic posting contract.")
            stage.columns = sorted(fields)
            stage.source = source
            stage._spool(validated_postings(records, fields))
            if not stage.count:
                raise ValueError("Input contains no publishable records.")
            stage._file.flush()
            stage.digest = stage._content_digest()
            return stage
        except BaseException:
            stage._cleanup()
            raise

    def _spool(self, rows):
        digest = hashlib.sha256()
        for row in rows:
            if not self.count:
                self.collection_batch = row["collection_batch"]
            elif row["collection_batch"] != self.collection_batch:
                self.mixed_collection_batches = True
            self.count += 1
            line = (json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n").encode()
            reserve_temporary(len(line))
            try:
                self._file.write(line)
            except BaseException:
                release_temporary(len(line))
                raise
            self._budget_state["bytes"] += len(line)
            digest.update(line)
            self.years[row["published_at"][:4]] += 1
            self.job_fields[row["job_field"]] += 1
            if len(self.sample) < 5:
                self.sample.append(row)
        if not self.count:
            raise ValueError("Input contains no publishable records.")
        self._file.flush()
        self.digest = digest.hexdigest()

    def _content_digest(self):
        digest = hashlib.sha256()
        with self._lock:
            self._file.seek(0)
            for line in self._file:
                digest.update(line)
        return digest.hexdigest()

    def records(self):
        with self._lock:
            self._file.seek(0)
            digest = hashlib.sha256()
            count = 0
            for line in self._file:
                digest.update(line)
                count += 1
                yield json.loads(line)
            if digest.hexdigest() != self.digest or count != self.count:
                raise RuntimeError("Reviewed posting content changed.")

    def review(self, dataset_id, title, *, collection_batch=None):
        if dataset_id != IRAN_CE_POSTINGS_ID or not title.strip():
            raise ValueError(f"A title and dataset ID {IRAN_CE_POSTINGS_ID} are required.")
        if collection_batch is not None and (self.mixed_collection_batches or self.collection_batch != collection_batch):
            raise ValueError("Posting collection_batch differs from the reviewed batch.")
        return {"schema": SCHEMA, "classification": "synthetic", "title": title.strip(),
                "row_count": self.count, "data": {"source": self.source, "stage": self,
                "mapping": {field: field for field in self.columns}}}

    def totals(self):
        return {"publication_years": dict(self.years), "job_fields": dict(self.job_fields)}
