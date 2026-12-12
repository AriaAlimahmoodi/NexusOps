"""Shared metadata and evaluation for retained computational metrics."""

from dataclasses import dataclass


@dataclass(frozen=True)
class MetricDefinition:
    version: str
    unit: str
    formula: str

    def evaluate(self, numerator, denominator, limitation=None):
        if limitation is None and denominator == 0:
            limitation = "zero_denominator"
        return {
            "metric_version": self.version,
            "unit": self.unit,
            "formula": self.formula,
            "numerator": numerator,
            "denominator": denominator,
            "result": None if limitation else 100 * (numerator / denominator),
            "status": "not_computable" if limitation else "computed",
            "limitation": limitation,
        }
