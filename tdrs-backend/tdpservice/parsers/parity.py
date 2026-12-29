"""Compare TANF Section 1 snapshots without reading or changing application data.

The database adapter must establish attempt readiness before setting ``ready``.
Generated storage identities are excluded here, not business values. In particular,
children on the same T3 source line are a multiset, not an ordered pair of slots.
"""

import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Iterable, Mapping, Sequence
from uuid import UUID

Payload = Mapping[str, Any]
RECORD_TYPES = ("T1", "T2", "T3")
IDENTITY_FIELDS = (
    "program_code", "section_name", "section_id", "stt_id", "user_id", "year",
    "quarter", "version", "is_program_audit", "original_filename", "file",
    "s3_versioning_id", "slug", "extension",
)
SUMMARY_FIELDS = (
    "status", "case_aggregates", "total_number_of_records_in_file",
    "total_number_of_records_created",
)
ERROR_FIELDS = (
    "row_number", "column_number", "item_number", "field_name", "rpt_month_year",
    "case_number", "error_message", "error_type", "fields_json", "values_json",
)
STORAGE_FIELDS = frozenset({"id", "datafile", "datafile_id", "line_number"})
CONTENT_TYPES = {
    parser: {f"search_indexes.{prefix}tanf_t{number}": f"T{number}" for number in range(1, 4)}
    for parser, prefix in (("python", ""), ("go", "shadow"))
}
ERROR_CATEGORIES = frozenset({"1", "2", "3", "4", "7"})
FINAL_STATUSES = frozenset({
    "Accepted", "Accepted with Errors", "Partially Accepted with Errors", "Rejected",
})
CODE_PATTERN = re.compile(r"[a-z][a-z0-9_\-]{0,63}\Z")


class Outcome(str, Enum):
    """Distinguish equality, approved differences, and incomplete comparisons."""

    EXACT = "exact_parity"
    ACCEPTED = "accepted_error_differences"
    DIFFERENT = "differences"
    NOT_COMPARABLE = "not_comparable"


@dataclass(frozen=True)
class ParsedRecord:
    """Keep storage identity separate from the complete persisted domain payload."""

    record_id: UUID | str = field(repr=False)
    datafile_id: int
    line_number: int | None
    values: Payload = field(repr=False)

    def payload(self) -> dict[str, Any]:
        """Return domain values without normalizing blanks, numbers, or strings."""
        return {key: value for key, value in self.values.items() if key not in STORAGE_FIELDS}


@dataclass(frozen=True)
class RecordSet:
    """Carry a field inventory even when a record table contains no rows."""

    fields: tuple[str, ...]
    rows: Sequence[ParsedRecord] = field(default_factory=tuple, repr=False)


@dataclass(frozen=True)
class ParserErrorSnapshot:
    """Represent active or deprecated errors without generated error identities."""

    file_id: int
    values: Payload = field(repr=False)
    content_type: str | None = None
    object_id: UUID | str | None = field(default=None, repr=False)
    deprecated: bool = False


@dataclass(frozen=True)
class ParseTiming:
    """Describe a lifecycle interval, not CPU time or peak process memory."""

    started_at: datetime | None = None
    finished_at: datetime | None = None

    def as_dict(self) -> dict[str, Any] | None:
        """Return unavailable for missing, naive, or reversed timestamps."""
        if not all(_aware(value) for value in (self.started_at, self.finished_at)):
            return None
        elapsed = (self.finished_at - self.started_at).total_seconds()
        if elapsed < 0:
            return None
        return {
            "started_at": self.started_at.isoformat(),
            "finished_at": self.finished_at.isoformat(),
            "elapsed_seconds": elapsed,
            "measurement": "lifecycle_wall_clock_including_finalization",
        }


@dataclass(frozen=True)
class ParserSnapshot:
    """Hold one parser's stored output; readiness defaults to unverified."""

    identity: Payload = field(repr=False)
    summary: Payload | None = field(repr=False)
    records: Mapping[str, RecordSet] = field(repr=False)
    errors: Sequence[ParserErrorSnapshot] = field(default_factory=tuple, repr=False)
    ready: bool = False
    reasons: tuple[str, ...] = ()
    submitted_at: datetime | None = None
    timing: ParseTiming = field(default_factory=ParseTiming)


@dataclass(frozen=True)
class ErrorDifferenceRule:
    """Allow a bounded, explicitly reviewed residual error signature per file.

    Paired rules may change only fields explicitly present in both selectors.
    All other context must match, including source row, case, and record link.
    No wildcard, regular-expression, or record/summary allowance is supported.
    """

    rule_id: str
    rationale: str = field(repr=False)
    reference: str
    python: Payload | None = field(repr=False)
    go: Payload | None = field(repr=False)
    max_occurrences: int
    program: str
    section: int

    def __post_init__(self) -> None:
        """Reject policies without explicit scope, signatures, and finite bounds."""
        if not isinstance(self.rule_id, str) or not CODE_PATTERN.fullmatch(self.rule_id):
            raise ValueError("A rule ID must be a short lowercase identifier")
        if not all(isinstance(value, str) and value.strip() for value in (self.rationale, self.reference)):
            raise ValueError("A rule needs a rationale and review reference")
        if self.program != "TAN" or type(self.section) is not int or self.section != 1:
            raise ValueError("Error policies must be scoped to TANF Section 1")
        if type(self.max_occurrences) is not int or self.max_occurrences < 1:
            raise ValueError("A rule needs a positive integer occurrence bound")
        if self.python is None and self.go is None:
            raise ValueError("A rule must describe at least one error signature")
        for selector in (self.python, self.go):
            _validate_selector(selector)


def load_error_rules(document: Any) -> tuple[ErrorDifferenceRule, ...]:
    """Validate decoded JSON policy data without accepting unknown options."""
    if not isinstance(document, list):
        raise ValueError("The error policy must be a list of rules")
    fields = set(ErrorDifferenceRule.__dataclass_fields__)
    rules = []
    for value in document:
        if not isinstance(value, dict) or set(value) != fields:
            raise ValueError("Every error policy rule must supply exactly the documented fields")
        rules.append(ErrorDifferenceRule(**value))
    _validate_rule_ids(rules)
    return tuple(rules)


@dataclass(frozen=True)
class Difference:
    """Store exact evidence internally and redact values only when rendering."""

    kind: str
    section: str
    model: str | None = None
    line_number: int | None = None
    fields: tuple[str, ...] = ()
    python: Any = field(default=None, repr=False)
    go: Any = field(default=None, repr=False)
    count: int = 1
    rule_id: str | None = None
    category: str | None = None

    def as_dict(self, show_values: bool = False) -> dict[str, Any]:
        """Never expose messages, JSON members, or payload values by default."""
        result = {
            "kind": self.kind, "section": self.section, "model": self.model,
            "line_number": self.line_number, "fields": list(self.fields),
            "count": self.count, "rule_id": self.rule_id,
            "category": self.category,
            "values_redacted": not show_values,
        }
        if show_values:
            result.update(python=self.python, go=self.go)
        return result


@dataclass
class _Findings:
    limit: int
    counts: Counter = field(default_factory=Counter)
    accepted_rules: Counter = field(default_factory=Counter)
    details: list[Difference] = field(default_factory=list)
    detail_count: int = 0

    def add(self, difference: Difference) -> None:
        """Count all findings even after the retained detail limit is reached."""
        if difference.rule_id:
            self.accepted_rules[difference.rule_id] += difference.count
        else:
            self.counts[difference.kind] += difference.count
        self.detail_count += 1
        if len(self.details) < self.limit:
            self.details.append(difference)


@dataclass(frozen=True)
class FileComparison:
    """Return comparison completeness independently of displayed detail limits."""

    file_id: int
    outcome: Outcome
    reasons: tuple[str, ...]
    record_counts: Payload
    error_counts: Payload
    difference_counts: Payload
    accepted_rule_counts: Payload
    differences: tuple[Difference, ...] = field(repr=False)
    details_truncated: bool = False
    submitted_at: datetime | None = None
    timing: Payload = field(default_factory=dict)

    def as_dict(self, show_values: bool = False) -> dict[str, Any]:
        """Expose only safe counts and identifiers unless raw values are requested."""
        return {
            "file_id": self.file_id, "outcome": self.outcome.value,
            "reasons": list(self.reasons), "record_counts": self.record_counts,
            "error_counts": self.error_counts, "difference_counts": self.difference_counts,
            "accepted_rule_counts": self.accepted_rule_counts,
            "differences": [item.as_dict(show_values) for item in self.differences],
            "details_truncated": self.details_truncated,
            "submitted_at": self.submitted_at.isoformat() if self.submitted_at else None,
            "timing": self.timing,
        }


@dataclass(frozen=True)
class ReportSelection:
    """Describe an already-resolved aware upload window or explicit file IDs."""

    submitted_from: datetime | None = None
    submitted_before: datetime | None = None
    timezone_name: str | None = None
    file_ids: tuple[int, ...] = ()

    def __post_init__(self) -> None:
        """Disallow all-time, mixed, incomplete, naive, or reversed selections."""
        has_window = self.submitted_from is not None or self.submitted_before is not None
        if has_window == bool(self.file_ids):
            raise ValueError("Supply either an upload window or explicit file IDs")
        if self.file_ids:
            if any(type(value) is not int or value < 1 for value in self.file_ids):
                raise ValueError("File IDs must be positive integers")
        elif not (_aware(self.submitted_from) and _aware(self.submitted_before) and self.timezone_name):
            raise ValueError("An upload window needs aware start/end boundaries and a timezone")
        elif self.submitted_from >= self.submitted_before:
            raise ValueError("The upload window end must follow its start")

    def as_dict(self) -> dict[str, Any]:
        """Retain the exclusive end and timezone in both report formats."""
        if self.file_ids:
            return {"mode": "file_ids", "file_ids": sorted(set(self.file_ids))}
        return {
            "mode": "submission_window", "timezone": self.timezone_name,
            "submitted_from": self.submitted_from.isoformat(),
            "submitted_before": self.submitted_before.isoformat(),
            "start_inclusive": True, "end_exclusive": True,
            "results": "current_stored_outputs_not_historical_snapshots",
        }


@dataclass(frozen=True)
class BatchReport:
    """Aggregate every selected submission, including unusable pairs."""

    selection: ReportSelection
    comparisons: Sequence[FileComparison]

    def __post_init__(self) -> None:
        """Prevent duplicate IDs from inflating selected and matched totals."""
        if len({item.file_id for item in self.comparisons}) != len(self.comparisons):
            raise ValueError("A batch must contain each selected file exactly once")

    @property
    def exit_code(self) -> int:
        """Give incomplete/empty input precedence over unexpected differences."""
        counts = Counter(item.outcome for item in self.comparisons)
        if not self.comparisons or counts[Outcome.NOT_COMPARABLE]:
            return 2
        return 1 if counts[Outcome.DIFFERENT] else 0

    def as_dict(self, show_values: bool = False) -> dict[str, Any]:
        """Keep selection and aggregate totals independent of per-file truncation."""
        outcomes = Counter(item.outcome.value for item in self.comparisons)
        reasons = Counter(reason for item in self.comparisons for reason in item.reasons)
        files = sorted(self.comparisons, key=_submission_order)
        return {
            "selection": self.selection.as_dict(),
            "outcome": "no_submissions" if not files else ("complete" if self.exit_code == 0 else "attention_required"),
            "exit_code": self.exit_code,
            "totals": {
                "selected": len(files),
                "compared": len(files) - outcomes[Outcome.NOT_COMPARABLE.value],
                **{outcome.value: outcomes[outcome.value] for outcome in Outcome},
                "not_comparable_reasons": dict(sorted(reasons.items())),
            },
            "files": [item.as_dict(show_values) for item in files],
        }


def compare_file(
    file_id: int,
    python: ParserSnapshot | None,
    go: ParserSnapshot | None,
    *,
    rules: Sequence[ErrorDifferenceRule] = (),
    detail_limit: int = 100,
) -> FileComparison:
    """Compare a completed same-source pair without inferring readiness from rows."""
    if type(file_id) is not int or file_id < 1:
        raise ValueError("A comparison requires a positive integer file ID")
    if type(detail_limit) is not int or detail_limit < 0:
        raise ValueError("The detail limit must be a nonnegative integer")
    _validate_rule_ids(rules)
    findings = _Findings(detail_limit)
    reasons = _readiness_reasons(python, go)
    record_counts, error_counts = {}, {}
    if not reasons:
        _compare_fields("identity", python.identity, go.identity, IDENTITY_FIELDS, findings)
        if findings.counts:
            reasons.add("source_identity_mismatch")
    if not reasons:
        _compare_fields("summary", python.summary, go.summary, SUMMARY_FIELDS, findings)
        record_counts = _compare_records(file_id, python, go, findings)
        error_counts = _compare_errors(file_id, python, go, rules, findings)
    outcome = _outcome(reasons, findings)
    return FileComparison(
        file_id, outcome, tuple(sorted(reasons)), record_counts, error_counts,
        dict(sorted(findings.counts.items())), dict(sorted(findings.accepted_rules.items())),
        tuple(findings.details), findings.detail_count > len(findings.details),
        python.submitted_at if python else None,
        {"python": python.timing.as_dict() if python else None, "go": go.timing.as_dict() if go else None},
    )


def render_json(report: BatchReport, *, show_values: bool = False) -> str:
    """Serialize a report without logging or printing any input payloads."""
    return json.dumps(report.as_dict(show_values), indent=2, sort_keys=True)


def render_text(report: BatchReport, *, show_values: bool = False) -> str:
    """Render a color-independent terminal summary and bounded per-file findings."""
    data = report.as_dict(show_values)
    lines = [f"Selection: {json.dumps(data['selection'], sort_keys=True)}"]
    lines.append(f"Outcome: {data['outcome']} | Exit code: {data['exit_code']}")
    lines.append(f"Totals: {json.dumps(data['totals'], sort_keys=True)}")
    for result in data["files"]:
        lines.append(f"File {result['file_id']} — {result['outcome']}")
        if result["reasons"]:
            lines.append(f"  Reasons: {', '.join(result['reasons'])}")
        lines.append(f"  Records: {json.dumps(result['record_counts'], sort_keys=True)}")
        lines.append(f"  Errors: {json.dumps(result['error_counts'], sort_keys=True)}")
        lines.append(f"  Differences: {json.dumps(result['difference_counts'], sort_keys=True)}")
        lines.append(f"  Accepted rules: {json.dumps(result['accepted_rule_counts'], sort_keys=True)}")
        lines.append(f"  Timing: {json.dumps(result['timing'], sort_keys=True)}")
        for difference in result["differences"]:
            lines.append(f"  {json.dumps(difference, sort_keys=True)}")
        if result["details_truncated"]:
            lines.append("  Details truncated; all differences are included in the counts.")
    return "\n".join(lines)


def _aware(value: datetime | None) -> bool:
    return isinstance(value, datetime) and value.utcoffset() is not None


def _submission_order(result: FileComparison) -> tuple[datetime, int]:
    return (result.submitted_at or datetime.min.replace(tzinfo=timezone.utc), result.file_id)


def _freeze(value: Any) -> tuple:
    if isinstance(value, Mapping):
        return ("object", tuple((key, _freeze(value[key])) for key in sorted(value)))
    if isinstance(value, (list, tuple)):
        return (type(value).__name__, tuple(_freeze(item) for item in value))
    if value is None or type(value) in (bool, int, float, str):
        return (type(value).__name__, value)
    raise ValueError("Parity payloads must contain JSON-compatible typed values")


def _fingerprint(value: Any) -> str:
    return json.dumps(_freeze(value), allow_nan=False)


def _outcome(reasons: set[str], findings: _Findings) -> Outcome:
    if reasons:
        return Outcome.NOT_COMPARABLE
    if findings.counts:
        return Outcome.DIFFERENT
    return Outcome.ACCEPTED if findings.accepted_rules else Outcome.EXACT


def _readiness_reasons(python: ParserSnapshot | None, go: ParserSnapshot | None) -> set[str]:
    reasons = set()
    for label, snapshot in (("python", python), ("go", go)):
        if snapshot is None:
            reasons.add(f"{label}_output_missing")
            continue
        if any(not isinstance(reason, str) or not CODE_PATTERN.fullmatch(reason) for reason in snapshot.reasons):
            raise ValueError("Readiness reasons must be safe identifiers, not payload values")
        reasons.update(snapshot.reasons)
        if not snapshot.ready:
            reasons.add(f"{label}_attempt_unverified")
        if not set(IDENTITY_FIELDS).issubset(snapshot.identity):
            reasons.add(f"{label}_identity_incomplete")
        if (snapshot.identity.get("program_code"), snapshot.identity.get("section_name"),
                snapshot.identity.get("is_program_audit")) != ("TAN", "Active Case Data", False):
            reasons.add(f"{label}_unsupported_scope")
        if snapshot.summary is None or not set(SUMMARY_FIELDS).issubset(snapshot.summary):
            reasons.add(f"{label}_summary_incomplete")
        elif snapshot.summary["status"] not in FINAL_STATUSES:
            reasons.add(f"{label}_summary_not_final")
        if set(snapshot.records) != set(RECORD_TYPES):
            reasons.add(f"{label}_record_models_incomplete")
    return reasons


def _compare_fields(section: str, python: Payload, go: Payload, fields: Iterable[str], findings: _Findings) -> None:
    for name in sorted(fields):
        left = {"present": name in python, "value": python.get(name)}
        right = {"present": name in go, "value": go.get(name)}
        if _freeze(left) != _freeze(right):
            findings.add(Difference(f"{section}_field", section, fields=(name,), python=left, go=right))


def _residuals(python: Sequence[Payload], go: Sequence[Payload]) -> tuple[Counter, Counter, dict[str, Payload]]:
    examples = {_fingerprint(item): item for item in (*python, *go)}
    left = Counter(_fingerprint(item) for item in python)
    right = Counter(_fingerprint(item) for item in go)
    return left - right, right - left, examples


def _compare_records(file_id: int, python: ParserSnapshot, go: ParserSnapshot, findings: _Findings) -> dict:
    counts = {}
    for model in RECORD_TYPES:
        left, right = python.records[model], go.records[model]
        counts[model] = {"python": len(left.rows), "go": len(right.rows)}
        inventories = [sorted(set(group.fields) - STORAGE_FIELDS) for group in (left, right)]
        if inventories[0] != inventories[1]:
            findings.add(Difference("record_schema", "records", model, python=inventories[0], go=inventories[1]))
        if len(left.rows) != len(right.rows):
            findings.add(Difference("record_count", "records", model, python=len(left.rows), go=len(right.rows)))
        groups = [_record_groups(file_id, model, group, findings) for group in (left, right)]
        for line in sorted(groups[0].keys() | groups[1].keys(), key=lambda value: (value is None, value or 0)):
            _compare_line(model, line, groups[0].get(line, []), groups[1].get(line, []), findings)
    counts["total"] = {label: sum(counts[model][label] for model in RECORD_TYPES) for label in ("python", "go")}
    return counts


def _record_groups(file_id: int, model: str, group: RecordSet, findings: _Findings) -> dict:
    groups = defaultdict(list)
    inventory = set(group.fields) - STORAGE_FIELDS
    for record in group.rows:
        line = record.line_number if type(record.line_number) is int and record.line_number > 0 else None
        if line is None:
            findings.add(Difference("invalid_line_number", "records", model))
        if record.datafile_id != file_id:
            findings.add(Difference("record_parent", "records", model, line))
        payload = record.payload()
        if set(payload) != inventory:
            findings.add(Difference("record_fields_incomplete", "records", model, line))
        groups[line].append(payload)
    return groups


def _compare_line(model: str, line: int | None, python: list[Payload], go: list[Payload], findings: _Findings) -> None:
    left, right, examples = _residuals(python, go)
    if sum(left.values()) == sum(right.values()) == 1:
        p, g = examples[next(iter(left))], examples[next(iter(right))]
        changed = _changed_fields(p, g)
        findings.add(Difference("record_fields", "records", model, line, changed, p, g))
        return
    ambiguous = bool(left and right)
    for side, residual in (("python", left), ("go", right)):
        for key, count in sorted(residual.items()):
            payload = examples[key]
            findings.add(Difference(
                "ambiguous_record" if ambiguous else f"{side}_only_record", "records", model,
                line, tuple(sorted(payload)), payload if side == "python" else None,
                payload if side == "go" else None, count,
            ))


def _changed_fields(python: Payload, go: Payload) -> tuple[str, ...]:
    return tuple(name for name in sorted(python.keys() | go.keys())
                 if (name in python) != (name in go) or _freeze(python.get(name)) != _freeze(go.get(name)))


def _error_payloads(
    file_id: int, snapshot: ParserSnapshot, findings: _Findings, *, parser: str,
) -> tuple[list[Payload], dict]:
    content_types = CONTENT_TYPES[parser]
    records = {
        (model, str(record.record_id)): {"line_number": record.line_number, "values": record.payload()}
        for model, group in snapshot.records.items() for record in group.rows
    }
    values, counts = [], Counter(active=0, deprecated=0, unresolved_references=0)
    for error in snapshot.errors:
        if error.deprecated:
            counts["deprecated"] += 1
            continue
        counts["active"] += 1
        if error.file_id != file_id:
            findings.add(Difference("error_parent", "errors"))
        if set(error.values) != set(ERROR_FIELDS):
            findings.add(Difference("error_fields_incomplete", "errors"))
        payload = {key: value for key, value in error.values.items() if key in ERROR_FIELDS}
        if error.content_type is not None and error.content_type not in content_types:
            diagnostic = {**payload, "content_type": error.content_type}
            findings.add(_error_difference(
                "error_record_table", diagnostic if parser == "python" else None,
                diagnostic if parser == "go" else None, ("content_type",),
            ))
        model = content_types.get(error.content_type, error.content_type)
        reference = records.get((model, str(error.object_id))) if error.object_id is not None else None
        if error.object_id is not None and reference is None:
            counts["unresolved_references"] += 1
        payload["record_type"] = model
        payload["record_reference"] = (
            {"state": "resolved", **reference} if reference else
            {"state": "unresolved" if error.object_id is not None else "none"}
        )
        values.append(payload)
    return values, dict(counts)


def _compare_errors(
    file_id: int, python: ParserSnapshot, go: ParserSnapshot,
    rules: Sequence[ErrorDifferenceRule], findings: _Findings,
) -> dict:
    p, p_counts = _error_payloads(file_id, python, findings, parser="python")
    g, g_counts = _error_payloads(file_id, go, findings, parser="go")
    left, right, examples = _residuals(p, g)
    counts = {"python": p_counts, "go": g_counts, "raw_unmatched_python": sum(left.values()),
              "raw_unmatched_go": sum(right.values())}
    for rule in rules:
        _apply_rule(rule, left, right, examples, findings)
    counts.update(unexpected_python=sum(left.values()), unexpected_go=sum(right.values()))
    _describe_error_residuals(left, right, examples, findings)
    return counts


def _validate_selector(selector: Payload | None) -> None:
    if selector is None:
        return
    required = {"error_type", "error_message", "field_name"}
    if not isinstance(selector, Mapping) or not required.issubset(selector) or not set(selector).issubset(ERROR_FIELDS):
        raise ValueError("An error signature needs category, exact message, and field; only error fields are allowed")
    if not isinstance(selector["error_type"], str) or selector["error_type"] not in ERROR_CATEGORIES:
        raise ValueError("An error signature needs a known category")
    if not isinstance(selector["error_message"], str):
        raise ValueError("An error signature needs a known category and literal message")
    if selector["field_name"] is not None and not isinstance(selector["field_name"], str):
        raise ValueError("An error field selector must be a string or null")
    _fingerprint(selector)


def _validate_rule_ids(rules: Sequence[ErrorDifferenceRule]) -> None:
    for rule in rules:
        rule.__post_init__()
    if len({rule.rule_id for rule in rules}) != len(rules):
        raise ValueError("Error policy rule IDs must be unique")


def _matches(payload: Payload, selector: Payload | None) -> bool:
    return selector is not None and all(key in payload and _freeze(payload[key]) == _freeze(value)
                                        for key, value in selector.items())


def _rule_candidates(residual: Counter, examples: Mapping[str, Payload], selector: Payload | None) -> list:
    if selector is None:
        return [None]
    return [key for key, count in sorted(residual.items()) if count and _matches(examples[key], selector)]


def _apply_rule(rule: ErrorDifferenceRule, left: Counter, right: Counter, examples: Mapping[str, Payload], findings: _Findings) -> None:
    remaining = rule.max_occurrences
    for p_key in _rule_candidates(left, examples, rule.python):
        for g_key in _rule_candidates(right, examples, rule.go):
            p, g = examples.get(p_key), examples.get(g_key)
            if p is not None and g is not None:
                allowed_fields = (rule.python.keys() & rule.go.keys()) - {
                    "row_number", "case_number", "rpt_month_year", "error_type",
                }
                if not set(_changed_fields(p, g)).issubset(allowed_fields):
                    continue
            count = min(remaining, left[p_key] if p_key else remaining, right[g_key] if g_key else remaining)
            if not count:
                continue
            source = p if p is not None else g
            findings.add(Difference("accepted_error_difference", "errors", python=p, go=g,
                                    count=count, rule_id=rule.rule_id, category=source["error_type"]))
            if p_key:
                left[p_key] -= count
            if g_key:
                right[g_key] -= count
            remaining -= count
            if not remaining:
                return


def _describe_error_residuals(left: Counter, right: Counter, examples: Mapping[str, Payload], findings: _Findings) -> None:
    groups = defaultdict(lambda: [Counter(), Counter()])
    anchor = ("row_number", "error_type", "case_number", "rpt_month_year", "record_type")
    for side, residual in enumerate((left, right)):
        for key, count in residual.items():
            if count:
                groups[_fingerprint({name: examples[key].get(name) for name in anchor})][side][key] = count
    for group in sorted(groups):
        p, g = groups[group]
        if sum(p.values()) == sum(g.values()) == 1:
            python, go = examples[next(iter(p))], examples[next(iter(g))]
            changed = _changed_fields(python, go)
            kind = "error_message" if changed == ("error_message",) else "error_metadata"
            findings.add(_error_difference(kind, python, go, changed))
        else:
            for side, residual in (("python", p), ("go", g)):
                for key, count in sorted(residual.items()):
                    payload = examples[key]
                    findings.add(_error_difference(f"{side}_only_error", payload if side == "python" else None,
                                                   payload if side == "go" else None, count=count))


def _error_difference(kind: str, python: Payload | None, go: Payload | None, fields: tuple = (), count: int = 1) -> Difference:
    payload = python if python is not None else go
    line = payload.get("row_number")
    model = payload.get("record_type")
    return Difference(kind, "errors", model if model in RECORD_TYPES else None,
                      line if type(line) is int and line > 0 else None, fields, python, go, count,
                      category=payload.get("error_type") if payload.get("error_type") in ERROR_CATEGORIES else None)
