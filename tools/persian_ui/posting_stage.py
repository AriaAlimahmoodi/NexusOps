"""Bounded disk staging for synthetic posting CSV uploads."""
import csv
import hashlib
import io
import json
from collections import Counter
from tempfile import TemporaryFile
from threading import BoundedSemaphore, Lock
from weakref import finalize

from tools.dataset_registry import canonical_mapping
from tools.persian_ui.synthetic_postings import IRAN_CE_POSTINGS_ID, SCHEMA, validated_postings

MAX_ROWS = 100_000
MAX_BYTES = 128 * 1024 * 1024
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
        self._cleanup = finalize(self, self._close, self._file)
        self._lock = Lock()
        self.sample = []
        self.years = Counter()
        self.job_fields = Counter()
        self.count = 0

    @staticmethod
    def _close(file):
        try:
            file.close()
        finally:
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
        digest = hashlib.sha256()
        size = 0
        with io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as stream:
            reader = csv.DictReader(stream, strict=True)
            if set(reader.fieldnames or ()) != fields or len(reader.fieldnames) != len(fields):
                raise ValueError("Expected 18 unique synthetic posting columns.")
            for row in validated_postings(reader, fields):
                self.count += 1
                if self.count > MAX_ROWS:
                    raise ValueError("Synthetic posting CSV exceeds 100,000 rows.")
                line = (json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n").encode()
                size += len(line)
                if size > MAX_BYTES:
                    raise ValueError("Validated posting records exceed the staging byte limit.")
                self._file.write(line)
                digest.update(line)
                self.years[row["published_at"][:4]] += 1
                self.job_fields[row["job_field"]] += 1
                if len(self.sample) < 5:
                    self.sample.append(row)
        if not self.count:
            raise ValueError("Expected at least one posting.")
        self._file.flush()
        self.digest = digest.hexdigest()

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

    def review(self, dataset_id, title):
        if dataset_id != IRAN_CE_POSTINGS_ID or not title.strip():
            raise ValueError(f"A title and dataset ID {IRAN_CE_POSTINGS_ID} are required.")
        return {"schema": SCHEMA, "classification": "synthetic", "title": title.strip(),
                "row_count": self.count, "data": {"source": self.source, "stage": self,
                "mapping": {field: field for field in self.columns}}}

    def totals(self):
        return {"publication_years": dict(self.years), "job_fields": dict(self.job_fields)}
