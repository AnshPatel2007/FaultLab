"""Shared evidence-aware verdict and measured-bound semantics for native fixtures."""
from __future__ import annotations


class Contracts:
    def __init__(self):
        self.checks = []

    def __call__(self, name, verdict, detail, **measurements):
        if verdict not in {"PASS", "FAIL", "INCONCLUSIVE"}:
            raise ValueError("Unsupported verdict")
        self.checks.append(dict(name=name, verdict=verdict, detail=detail, **measurements))

    def bound(self, name, measured, limit, detail, *, complete, minimum=False):
        """Keep an observed violation, even when other required evidence is missing."""
        if measured is not None and (type(measured) is not int or measured < 0):
            raise ValueError("A duration must be a nonnegative integer or unmeasured")
        if type(limit) is not int or limit <= 0:
            raise ValueError("A duration limit must be a positive integer")
        violated = measured is not None and (measured < limit if minimum else measured > limit)
        verdict = "FAIL" if violated else "PASS" if complete and measured is not None else "INCONCLUSIVE"
        self(name, verdict, detail, measured_ns=None if measured is None else str(measured),
             limit_ns=str(limit), comparison="at_least" if minimum else "at_most")

    def report(self, *, run_id=None, metrics=None, fixture=None):
        verdict = ("INCONCLUSIVE" if not self.checks or any(c["verdict"] == "INCONCLUSIVE" for c in self.checks)
                   else "FAIL" if any(c["verdict"] == "FAIL" for c in self.checks) else "PASS")
        report = dict(schema_version=1, verdict=verdict,
                      exit_code={"PASS": 0, "FAIL": 1, "INCONCLUSIVE": 2}[verdict],
                      checks=self.checks, metrics=metrics or {})
        if run_id is not None:
            report["run_id"] = run_id
        if fixture is not None:
            report["fixture"] = fixture
        return report
