"""Durable quota pacing for a single authorized model provider."""
from dataclasses import dataclass, field
import json
from pathlib import Path
from random import uniform
from time import time
import re
from collections.abc import Callable

QUOTA_HEADERS = frozenset({
    "retry-after", "x-ratelimit-limit-requests", "x-ratelimit-limit-tokens",
    "x-ratelimit-remaining-requests", "x-ratelimit-remaining-tokens",
    "x-ratelimit-reset-requests", "x-ratelimit-reset-tokens",
})
_DIMENSIONS = {"requests per minute": "RPM", "requests per day": "RPD",
               "tokens per minute": "TPM", "tokens per day": "TPD"}


def quota_headers(headers):
    return {key.lower(): str(value)[:80] for key, value in headers.items()
            if key.lower() in QUOTA_HEADERS}


def reset_seconds(value):
    if not value or not re.fullmatch(r"(?:[0-9]+(?:\.[0-9]+)?(?:ms|s|m|h|d))+", value):
        return 0.0
    units = {"ms": .001, "s": 1, "m": 60, "h": 3600, "d": 86400}
    return sum(float(amount) * units[unit] for amount, unit in
               re.findall(r"([0-9]+(?:\.[0-9]+)?)(ms|s|m|h|d)", value))


@dataclass
class QuotaSchedule:
    path: Path
    clock: Callable[[], float] = time
    jitter: Callable[[float, float], float] = field(default=uniform)
    state: dict = field(init=False)

    def __post_init__(self):
        self.state = json.loads(self.path.read_text(encoding="utf-8")) if self.path.exists() else {}

    @property
    def delay(self):
        return max(0.0, self.state.get("not_before", 0) - self.clock())

    def observe(self, headers, *, used_tokens=0, limited=False, retry_after=None, dimension=None):
        headers = quota_headers(headers)
        failures = self.state.get("consecutive_limits", 0) + 1 if limited else 0
        delay = 0.0
        if limited:
            # Honor provider delays even when a local retry budget is shorter.
            delay = max(retry_after or 0, min(300, 2 ** min(failures, 8)),
                        reset_seconds(headers.get("x-ratelimit-reset-tokens"))
                        if dimension in (None, "TPM") else 0)
            delay += self.jitter(0, 1)
        else:
            rate = headers.get("x-ratelimit-limit-tokens", "")
            remaining = headers.get("x-ratelimit-remaining-tokens", "")
            requests = headers.get("x-ratelimit-remaining-requests", "")
            if rate.isdecimal() and int(rate) and used_tokens:
                delay = 60 * used_tokens / int(rate)
            if remaining.isdecimal() and int(remaining) < used_tokens:
                delay = max(delay, reset_seconds(headers.get("x-ratelimit-reset-tokens")))
            if requests == "0":
                delay = max(delay, reset_seconds(headers.get("x-ratelimit-reset-requests")))
        self.state = {"not_before": self.clock()+delay, "headers": headers,
                      "consecutive_limits": failures, "dimension": dimension,
                      "last_usage_tokens": used_tokens}
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(self.state, indent=2)+"\n", encoding="utf-8")
        temporary.replace(self.path)
