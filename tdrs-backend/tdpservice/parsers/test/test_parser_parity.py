"""Behavior tests for strict, read-only parser snapshot comparison."""

import json
from copy import deepcopy
from dataclasses import asdict, replace
from datetime import datetime, timedelta, timezone
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest

from tdpservice.parsers.parity import (
    ERROR_FIELDS,
    IDENTITY_FIELDS,
    BatchReport,
    ErrorDifferenceRule,
    FileComparison,
    Outcome,
    ParsedRecord,
    ParserErrorSnapshot,
    ParserSnapshot,
    ParseTiming,
    RecordSet,
    ReportSelection,
    compare_file,
    load_error_rules,
    render_json,
    render_text,
)

UTC = timezone.utc
START = datetime(2026, 11, 1, tzinfo=UTC)
END = datetime(2026, 12, 1, tzinfo=UTC)
SENSITIVE = "sensitive-synthetic-sentinel"
RECORD_FIELDS = ("RecordType", "CASE_NUMBER", "SSN", "VALUE")


def record(line: int | None = 2, file_id: int = 123, **values: object) -> ParsedRecord:
    """Build synthetic domain values with independent storage UUIDs."""
    return ParsedRecord(uuid4(), file_id, line, {
        "RecordType": "T3", "CASE_NUMBER": "00000000001", "SSN": "000000001",
        "VALUE": None, **values,
    })


def error(file_id: int = 123, **values: object) -> ParserErrorSnapshot:
    """Build a complete synthetic persisted error without touching the database."""
    payload = dict.fromkeys(ERROR_FIELDS)
    payload.update(row_number=2, error_type="3", field_name="SSN", error_message="Invalid SSN",
                   fields_json=["SSN"], values_json={"SSN": "000000001"})
    payload.update(values)
    return ParserErrorSnapshot(file_id, payload)


def snapshot(
    *, rows: tuple[ParsedRecord, ...] = (), errors: tuple[ParserErrorSnapshot, ...] = (),
    model: str = "T3", **changes: object,
) -> ParserSnapshot:
    """Explicitly attest readiness for isolated comparison behavior tests."""
    identity = dict.fromkeys(IDENTITY_FIELDS)
    identity.update(program_code="TAN", section_name="Active Case Data", section_id=1, stt_id=2,
                    user_id=3, year=2026, quarter="Q1", version=1, is_program_audit=False,
                    original_filename="synthetic.txt", file="synthetic/object", extension="txt")
    records = {name: RecordSet(RECORD_FIELDS, rows if name == model else ()) for name in ("T1", "T2", "T3")}
    values = {
        "identity": identity,
        "summary": {"status": "Accepted", "case_aggregates": {},
                    "total_number_of_records_in_file": len(rows), "total_number_of_records_created": len(rows)},
        "records": records, "errors": errors, "ready": True, "submitted_at": START,
    }
    return ParserSnapshot(**{**values, **changes})


def rule(**changes: object) -> ErrorDifferenceRule:
    """Represent an explicit synthetic review, never a default production allowance."""
    signature = {"error_type": "3", "field_name": "SSN", "error_message": "Invalid SSN"}
    values = {
        "rule_id": "column_representation", "rationale": "Synthetic test review",
        "reference": "synthetic-review", "python": {**signature, "column_number": "1"},
        "go": {**signature, "column_number": None}, "max_occurrences": 1, "program": "TAN", "section": 1,
    }
    return ErrorDifferenceRule(**{**values, **changes})


def compare_errors(
    python: tuple[ParserErrorSnapshot, ...], go: tuple[ParserErrorSnapshot, ...], **options: object,
) -> FileComparison:
    """Compare error-bearing snapshots with identical stored summary values."""
    return compare_file(123, snapshot(errors=python), snapshot(errors=go), **options)


def batch(*results: FileComparison, selection: ReportSelection | None = None) -> BatchReport:
    """Keep the upload selection separate from pure payload comparisons."""
    return BatchReport(selection or ReportSelection(START, END, "UTC"), results)


@pytest.mark.parametrize("model", ["T1", "T2", "T3"])
def test_same_domain_values_ignore_generated_ids_and_input_order(model: str) -> None:
    """Exact matches do not depend on insertion order or generated UUIDs."""
    python = snapshot(rows=(record(2), record(3)), model=model)
    go = snapshot(rows=(record(3), record(2)), model=model)
    before = deepcopy((python, go))

    result = compare_file(123, python, go)

    assert result.outcome == Outcome.EXACT
    assert result.record_counts[model] == {"python": 2, "go": 2}
    assert result.record_counts["total"] == {"python": 2, "go": 2}
    assert result.differences == ()
    assert (python, go) == before


@pytest.mark.parametrize("python,go", [
    (None, ""), (None, 0), ("", 0), ("0001", "1"), (" 1", "1"), ("1 ", "1"),
    (1, "1"), (True, 1), (1, 1.0), (False, 0),
])
def test_record_values_are_compared_without_lossy_normalization(python: object, go: object) -> None:
    """Blank, null, boolean, numeric, and padded string values stay distinct."""
    result = compare_file(123, snapshot(rows=(record(VALUE=python),)), snapshot(rows=(record(VALUE=go),)))

    assert result.outcome == Outcome.DIFFERENT
    assert result.difference_counts == {"record_fields": 1}
    assert result.differences[0].fields == ("VALUE",)


def test_swapping_lines_cannot_pass_on_matching_total_counts() -> None:
    """A payload on the wrong source line is not the same record."""
    result = compare_file(123, snapshot(rows=(record(2, VALUE=1), record(3, VALUE=2))),
                          snapshot(rows=(record(2, VALUE=2), record(3, VALUE=1))))

    assert result.record_counts["T3"] == {"python": 2, "go": 2}
    assert result.difference_counts == {"record_fields": 2}
    assert [item.line_number for item in result.differences] == [2, 3]


def test_two_children_on_one_line_are_an_unordered_multiset() -> None:
    """T3 comparison does not invent a persisted child-slot index."""
    python = snapshot(rows=(record(SSN="000000001"), record(SSN="000000002")))
    go = snapshot(rows=(record(SSN="000000002"), record(SSN="000000001")))
    assert compare_file(123, python, go).outcome == Outcome.EXACT


def test_duplicate_children_preserve_multiplicity() -> None:
    """Identical children cannot disappear through set or line-key deduplication."""
    result = compare_file(123, snapshot(rows=(record(), record())), snapshot(rows=(record(),)))

    assert result.outcome == Outcome.DIFFERENT
    assert result.record_counts["T3"] == {"python": 2, "go": 1}
    assert result.difference_counts["python_only_record"] == 1
    assert result.difference_counts["record_count"] == 1


def test_exact_child_cancellation_leaves_one_unambiguous_field_difference() -> None:
    """Cancel exact matches before pairing a single remaining child per side."""
    result = compare_file(123, snapshot(rows=(record(VALUE=1), record(VALUE=2))),
                          snapshot(rows=(record(VALUE=3), record(VALUE=1))))

    assert result.difference_counts == {"record_fields": 1}
    assert result.differences[0].python["VALUE"] == 2
    assert result.differences[0].go["VALUE"] == 3


def test_ambiguous_children_remain_unmatched_instead_of_inventing_pairings() -> None:
    """Two changed children provide no trustworthy slot-to-slot mapping."""
    result = compare_file(123, snapshot(rows=(record(VALUE=1), record(VALUE=2))),
                          snapshot(rows=(record(VALUE=3), record(VALUE=4))))

    assert result.difference_counts == {"ambiguous_record": 4}
    assert all(item.kind != "record_fields" for item in result.differences)
    assert all(item.line_number == 2 for item in result.differences)


@pytest.mark.parametrize("line", [None, 0, -1, "2", True])
def test_invalid_line_numbers_are_highlighted_even_when_payloads_match(line: object) -> None:
    """An identical payload cannot conceal missing or malformed source identity."""
    result = compare_file(123, snapshot(rows=(record(line),)), snapshot(rows=(record(line),)))

    assert result.outcome == Outcome.DIFFERENT
    assert result.difference_counts == {"invalid_line_number": 2}


def test_record_parent_and_schema_drift_cannot_be_ignored() -> None:
    """Check field inventories even for empty tables and reject wrong parents."""
    python = snapshot(rows=(record(file_id=999),))
    go = snapshot()
    go.records["T1"] = RecordSet(("unexpected_field",))
    result = compare_file(123, python, go)

    assert result.difference_counts["record_parent"] == 1
    assert result.difference_counts["record_schema"] == 1
    assert result.difference_counts["record_count"] == 1


def test_missing_payload_fields_are_not_equated_with_null() -> None:
    """Matching declared schemas are not enough when a payload omits a field."""
    python = snapshot(rows=(record(),))
    child = record()
    child.values.pop("VALUE")
    result = compare_file(123, python, snapshot(rows=(child,)))

    assert result.difference_counts["record_fields_incomplete"] == 1
    assert result.difference_counts["record_fields"] == 1


def test_generated_record_fields_are_not_business_values() -> None:
    """A snapshot adapter may include storage keys without comparing UUIDs."""
    python = snapshot(rows=(record(id="python-uuid", datafile_id=123, line_number=2),))
    go = snapshot(rows=(record(id="go-uuid", datafile_id=123, line_number=2),))
    assert compare_file(123, python, go).outcome == Outcome.EXACT


@pytest.mark.parametrize("status", ["Accepted", "Accepted with Errors", "Partially Accepted with Errors", "Rejected"])
def test_completed_validation_outcomes_are_comparable(status: str) -> None:
    """Validation rejection is distinct from an incomplete technical attempt."""
    value = snapshot()
    value.summary["status"] = status
    assert compare_file(123, value, value).outcome == Outcome.EXACT


def test_summary_semantics_remain_strict_when_actual_records_match() -> None:
    """Logical-versus-physical summary totals are a real discrepancy."""
    python, go = snapshot(rows=(record(), record())), snapshot(rows=(record(), record()))
    go.summary["total_number_of_records_in_file"] = 1
    result = compare_file(123, python, go, rules=(rule(),))

    assert result.record_counts["T3"] == {"python": 2, "go": 2}
    assert result.outcome == Outcome.DIFFERENT
    assert result.difference_counts == {"summary_field": 1}
    assert result.accepted_rule_counts == {}


@pytest.mark.parametrize("change,reason", [
    ({"ready": False}, "go_attempt_unverified"),
    ({"summary": None}, "go_summary_incomplete"),
    ({"summary": {}}, "go_summary_incomplete"),
    ({"records": {}}, "go_record_models_incomplete"),
    ({"reasons": ("pending_shadow_attempt",)}, "pending_shadow_attempt"),
])
def test_unverified_or_incomplete_snapshots_cannot_pass(change: dict, reason: str) -> None:
    """Readiness failures take precedence over matching available values."""
    result = compare_file(123, snapshot(), snapshot(**change))

    assert result.outcome == Outcome.NOT_COMPARABLE
    assert reason in result.reasons
    assert result.record_counts == {}


@pytest.mark.parametrize("label", ["python", "go"])
def test_absent_output_is_not_a_zero_record_match(label: str) -> None:
    """Missing outputs must not look like two successfully parsed empty files."""
    result = compare_file(123, None if label == "python" else snapshot(), None if label == "go" else snapshot())
    assert result.outcome == Outcome.NOT_COMPARABLE
    assert result.reasons == (f"{label}_output_missing",)


def test_pending_summary_and_unsupported_scope_are_explicit() -> None:
    """An unfinished or audit submission remains outside comparable scope."""
    python, go = snapshot(), snapshot()
    go.summary["status"] = "Pending"
    go.identity["is_program_audit"] = True
    result = compare_file(123, python, go)
    assert result.reasons == ("go_summary_not_final", "go_unsupported_scope")


def test_identity_mismatch_prevents_output_comparison() -> None:
    """Do not compare payloads from different versions of the source object."""
    python, go = snapshot(), snapshot(rows=(record(),))
    go.identity["s3_versioning_id"] = "another-version"
    result = compare_file(123, python, go)

    assert result.outcome == Outcome.NOT_COMPARABLE
    assert result.reasons == ("source_identity_mismatch",)
    assert result.difference_counts == {"identity_field": 1}
    assert result.record_counts == {}


def test_missing_identity_is_not_accepted_and_raw_reasons_are_rejected() -> None:
    """Require complete source evidence and safe diagnostic reason identifiers."""
    value = snapshot()
    value.identity.pop("file")
    assert "go_identity_incomplete" in compare_file(123, snapshot(), value).reasons
    with pytest.raises(ValueError, match="safe identifiers"):
        compare_file(123, snapshot(), snapshot(reasons=(f"Failed: {SENSITIVE}",)))


@pytest.mark.parametrize("category", ["1", "2", "3", "4", "7"])
def test_all_error_categories_preserve_duplicate_multiplicity(category: str) -> None:
    """Every category retains the number of otherwise identical errors."""
    value = error(error_type=category)
    result = compare_errors((value, value), (value,))

    assert result.outcome == Outcome.DIFFERENT
    assert result.error_counts["python"]["active"] == 2
    assert result.error_counts["unexpected_python"] == 1
    assert result.difference_counts == {"python_only_error": 1}


def test_deprecated_errors_are_excluded_but_counted() -> None:
    """Historical errors do not alter the active error comparison."""
    value = error()
    result = compare_errors((value, replace(value, deprecated=True)), (value,))

    assert result.outcome == Outcome.EXACT
    assert result.error_counts["python"] == {"active": 1, "deprecated": 1, "unresolved_references": 0}


def test_file_level_errors_with_null_record_links_are_compared() -> None:
    """Record-less header errors must not disappear from comparison."""
    value = error(row_number=None, field_name=None, error_type="1", error_message="No header")
    assert compare_errors((value,), (value,)).outcome == Outcome.EXACT
    result = compare_errors((value,), ())
    assert result.difference_counts == {"python_only_error": 1}
    assert result.differences[0].line_number is None


def test_error_reference_normalization_uses_explicit_model_pairs_and_payloads() -> None:
    """Normalize storage identities while preserving semantic record links."""
    p_record, g_record = record(), record()
    python = snapshot(
        rows=(p_record,),
        errors=(replace(error(), content_type="search_indexes.tanf_t3", object_id=p_record.record_id),),
    )
    go = snapshot(
        rows=(g_record,),
        errors=(replace(error(), content_type="search_indexes.shadowtanf_t3", object_id=g_record.record_id),),
    )

    assert compare_file(123, python, go).outcome == Outcome.EXACT
    wrong_link = replace(go.errors[0], object_id=uuid4())
    result = compare_file(123, python, replace(go, errors=(wrong_link,)))
    assert result.difference_counts == {"error_metadata": 1}
    assert result.error_counts["go"]["unresolved_references"] == 1


def test_dangling_references_are_preserved_without_comparing_generated_uuids() -> None:
    """Expose unresolved link counts without treating random UUIDs as values."""
    python = replace(error(), content_type="search_indexes.tanf_t3", object_id=uuid4())
    go = replace(error(), content_type="search_indexes.shadowtanf_t3", object_id=uuid4())
    result = compare_errors((python,), (go,))

    assert result.outcome == Outcome.EXACT
    assert result.error_counts["python"]["unresolved_references"] == 1
    assert result.error_counts["go"]["unresolved_references"] == 1


@pytest.mark.parametrize("model", ["T1", "T2", "T3"])
@pytest.mark.parametrize("side", ["python", "go"])
@pytest.mark.parametrize("reference", ["resolved", "unresolved", "none"])
def test_wrong_table_error_references_cannot_match(model: str, side: str, reference: str) -> None:
    """Validate each parser's table family before normalizing record references."""
    snapshots = {}
    for label, prefix in (("python", ""), ("go", "shadow")):
        row = record(RecordType=model)
        object_id = row.record_id if reference == "resolved" else uuid4() if reference == "unresolved" else None
        if label == side:
            prefix = "shadow" if label == "python" else ""
        value = replace(error(), content_type=f"search_indexes.{prefix}tanf_{model.lower()}", object_id=object_id)
        snapshots[label] = snapshot(rows=(row,), errors=(value,), model=model)

    result = compare_file(123, snapshots["python"], snapshots["go"])

    assert result.outcome == Outcome.DIFFERENT
    assert result.difference_counts["error_record_table"] == 1
    finding = next(item for item in result.differences if item.kind == "error_record_table")
    assert finding.fields == ("content_type",)
    assert finding.line_number == 2
    assert finding.category == "3"
    assert getattr(finding, side)["content_type"] == snapshots[side].errors[0].content_type
    if reference != "none":
        assert result.error_counts[side]["unresolved_references"] == 1
    hidden = compare_file(123, snapshots["python"], snapshots["go"], detail_limit=0)
    assert hidden.outcome == Outcome.DIFFERENT
    assert hidden.difference_counts == result.difference_counts


def test_wrong_table_error_references_cannot_be_approved_by_policy() -> None:
    """An error allowance cannot suppress a structural table-family finding."""
    value = replace(error(), content_type="search_indexes.tanf_t3", object_id=uuid4())
    result = compare_errors((), (value,), rules=(rule(python=None),))

    assert result.outcome == Outcome.DIFFERENT
    assert result.difference_counts == {"error_record_table": 1}
    assert result.accepted_rule_counts == {"column_representation": 1}


def test_message_and_metadata_changes_are_distinguished_when_pairing_is_unambiguous() -> None:
    """Label single changed errors without hiding the changed property."""
    value = error()
    message = compare_errors((value,), (error(error_message="Different message"),))
    metadata = compare_errors((value,), (error(column_number="1"),))

    assert message.difference_counts == {"error_message": 1}
    assert metadata.difference_counts == {"error_metadata": 1}


def test_multiple_changed_errors_are_not_fuzzily_paired() -> None:
    """Retain ambiguous residual errors instead of inventing a pairing."""
    result = compare_errors((error(error_message="A"), error(error_message="B")),
                            (error(error_message="C"), error(error_message="D")))
    assert result.difference_counts == {"go_only_error": 2, "python_only_error": 2}


@pytest.mark.parametrize("python,go,equal", [
    ({"a": 1, "b": [2, 3]}, {"b": [2, 3], "a": 1}, True),
    ({"a": None}, {}, False), ({"a": 1}, {"a": "1"}, False),
    ({"a": True}, {"a": 1}, False), (["a", "b"], ["b", "a"], False),
    (None, {}, False),
])
def test_json_object_order_is_ignored_but_types_keys_and_array_order_are_not(
    python: object, go: object, equal: bool,
) -> None:
    """Only JSON object insertion order is semantically irrelevant."""
    result = compare_errors((error(values_json=python),), (error(values_json=go),))
    assert (result.outcome == Outcome.EXACT) is equal


def test_error_payload_inventory_and_parent_are_checked() -> None:
    """Incomplete payloads and errors attached to another file cannot pass."""
    value = error(file_id=456)
    value.values.pop("column_number")
    result = compare_errors((value,), (error(),))
    assert result.difference_counts["error_parent"] == 1
    assert result.difference_counts["error_fields_incomplete"] == 1


def test_strict_mode_does_not_automatically_accept_known_representation_differences() -> None:
    """A known representation difference needs an explicitly supplied rule."""
    python, go = (error(column_number="1"),), (error(column_number=None),)
    strict = compare_errors(python, go)
    accepted = compare_errors(python, go, rules=(rule(),))

    assert strict.outcome == Outcome.DIFFERENT
    assert accepted.outcome == Outcome.ACCEPTED
    assert accepted.difference_counts == {}
    assert accepted.accepted_rule_counts == {"column_representation": 1}
    assert accepted.error_counts["raw_unmatched_python"] == 1
    assert accepted.error_counts["raw_unmatched_go"] == 1
    assert accepted.error_counts["unexpected_python"] == accepted.error_counts["unexpected_go"] == 0


@pytest.mark.parametrize("change", [
    {"row_number": 3}, {"case_number": "other-case"}, {"rpt_month_year": 202611},
    {"values_json": {"SSN": "000000002"}}, {"error_type": "4"}, {"field_name": "DATE_OF_BIRTH"},
])
def test_paired_allowance_cannot_hide_unreviewed_context_or_payload_changes(change: dict) -> None:
    """A column-only allowance cannot conceal other semantic differences."""
    result = compare_errors((error(column_number="1"),), (error(column_number=None, **change),), rules=(rule(),))
    assert result.outcome == Outcome.DIFFERENT
    assert result.accepted_rule_counts == {}


def test_policy_occurrence_budget_and_consumption_are_enforced() -> None:
    """Each approved occurrence can be consumed once and only within its bound."""
    python, go = error(column_number="1"), error(column_number=None)
    result = compare_errors((python, python), (go, go), rules=(rule(),))

    assert result.outcome == Outcome.DIFFERENT
    assert result.accepted_rule_counts == {"column_representation": 1}
    assert result.error_counts["unexpected_python"] == result.error_counts["unexpected_go"] == 1
    allowed = compare_errors((python,), (go,), rules=(rule(), rule(rule_id="second_rule")))
    assert allowed.accepted_rule_counts == {"column_representation": 1}


@pytest.mark.parametrize("side", ["python", "go"])
def test_explicit_one_sided_rules_can_accept_bounded_missing_or_extra_errors(side: str) -> None:
    """One-sided differences require explicit side-specific reviewed signatures."""
    p_rule = rule()
    signature = p_rule.python if side == "python" else p_rule.go
    allowed = replace(p_rule, python=signature if side == "python" else None,
                      go=signature if side == "go" else None)
    value = error(column_number="1" if side == "python" else None)
    result = compare_errors((value,) if side == "python" else (),
                            (value,) if side == "go" else (), rules=(allowed,))
    assert result.outcome == Outcome.ACCEPTED


@pytest.mark.parametrize("changes", [
    {"program": "SSP"}, {"section": 2}, {"section": True}, {"max_occurrences": 0},
    {"max_occurrences": True}, {"max_occurrences": "1"}, {"rationale": ""}, {"reference": " "},
    {"rule_id": "unsafe rule name"}, {"python": None, "go": None},
    {"python": {}}, {"python": {"error_type": "3"}},
    {"python": {"error_type": "3", "error_message": "Invalid", "field_name": "SSN", "record_count": 1}},
    {"python": {"error_type": "99", "error_message": "Invalid", "field_name": "SSN"}},
    {"python": {"error_type": "3", "error_message": None, "field_name": "SSN"}},
    {"python": {"error_type": "3", "error_message": "Invalid", "field_name": []}},
])
def test_malformed_overbroad_or_wrong_scope_policies_are_rejected(changes: dict) -> None:
    """Fail closed on incomplete, unrestricted, or out-of-scope rule inputs."""
    with pytest.raises(ValueError):
        rule(**changes)


def test_decoded_json_policy_rejects_unknown_missing_or_duplicate_fields() -> None:
    """Validate the complete policy schema rather than ignoring typos."""
    values = asdict(rule())
    assert load_error_rules([values]) == (rule(),)
    for document in ({}, [dict(values, unknown=True)], [{"rule_id": "missing_fields"}], [values, values]):
        with pytest.raises(ValueError):
            load_error_rules(document)
    with pytest.raises(ValueError, match="unique"):
        compare_errors((), (), rules=(rule(), rule()))


def test_exact_errors_do_not_consume_an_allowance() -> None:
    """Only residual discrepancies may consume reviewed occurrences."""
    value = error(column_number="1")
    result = compare_errors((value,), (value,), rules=(rule(),))
    assert result.outcome == Outcome.EXACT
    assert result.accepted_rule_counts == {}


def test_paired_rules_cannot_approve_location_or_category_changes_even_when_selected() -> None:
    """Explicit signatures cannot opt out of same-case and same-location context."""
    allowed = rule(
        python={"error_type": "3", "error_message": "Invalid SSN", "field_name": "SSN", "row_number": 2},
        go={"error_type": "4", "error_message": "Invalid SSN", "field_name": "SSN", "row_number": 3},
    )
    result = compare_errors((error(row_number=2, error_type="3"),),
                            (error(row_number=3, error_type="4"),), rules=(allowed,))
    assert result.outcome == Outcome.DIFFERENT
    assert result.accepted_rule_counts == {}


def test_mutated_policy_signatures_are_revalidated_before_comparison() -> None:
    """Mutable decoded dictionaries cannot bypass fail-closed rule validation."""
    allowed = rule()
    allowed.python.clear()
    with pytest.raises(ValueError, match="signature"):
        compare_errors((), (), rules=(allowed,))


def test_accepted_counts_remain_visible_when_all_detail_is_truncated() -> None:
    """Diagnostic limits do not turn approved differences into exact equality."""
    result = compare_errors((error(column_number="1"),), (error(column_number=None),),
                            rules=(rule(),), detail_limit=0)
    assert result.outcome == Outcome.ACCEPTED
    assert result.accepted_rule_counts == {"column_representation": 1}
    assert result.differences == ()
    assert result.details_truncated
    assert "column_representation" in render_text(batch(result))


def test_redacted_error_diagnostics_still_identify_the_category_and_source_line() -> None:
    """Operators can locate an error without revealing its message or values."""
    result = compare_errors((error(error_message=SENSITIVE),), ())
    detail = batch(result).as_dict()["files"][0]["differences"][0]
    assert detail["category"] == "3"
    assert detail["line_number"] == 2
    assert SENSITIVE not in render_json(batch(result))


@pytest.mark.parametrize("show_values", [False, True])
def test_rendering_redacts_nested_values_and_messages_without_affecting_comparison(show_values: bool) -> None:
    """Raw diagnostics require opt-in and never change comparison strictness."""
    python = snapshot(rows=(record(SSN=SENSITIVE),), errors=(error(error_message=SENSITIVE),))
    go = snapshot(rows=(record(),), errors=(error(values_json={"nested": {"secret": SENSITIVE}}),))
    result = compare_file(123, python, go)
    report = batch(result)

    for output in (render_text(report, show_values=show_values), render_json(report, show_values=show_values)):
        assert (SENSITIVE in output) is show_values
        assert "SSN" in output
    assert SENSITIVE not in repr(result)
    assert result.outcome == Outcome.DIFFERENT


def test_identity_filenames_keys_and_nested_summary_values_are_redacted() -> None:
    """Treat source metadata and nested aggregate values as sensitive too."""
    python, go = snapshot(), snapshot()
    go.identity["file"] = SENSITIVE
    identity_report = batch(compare_file(123, python, go))
    assert SENSITIVE not in render_json(identity_report)
    go = snapshot()
    go.summary["case_aggregates"] = {"secret": SENSITIVE}
    summary_report = batch(compare_file(123, python, go))
    assert SENSITIVE not in render_text(summary_report)
    assert SENSITIVE in render_json(summary_report, show_values=True)


def test_detail_limits_do_not_change_outcomes_or_full_difference_counts() -> None:
    """Bound retained diagnostic payloads, never the counted discrepancies."""
    python = snapshot(rows=(record(2), record(3), record(4)))
    go = snapshot(rows=(record(2, VALUE=1), record(3, VALUE=1), record(4, VALUE=1)))
    full = compare_file(123, python, go)
    limited = compare_file(123, python, go, detail_limit=1)
    hidden = compare_file(123, python, go, detail_limit=0)

    assert limited.outcome == hidden.outcome == full.outcome == Outcome.DIFFERENT
    assert limited.difference_counts == hidden.difference_counts == full.difference_counts == {"record_fields": 3}
    assert len(limited.differences) == 1
    assert hidden.differences == ()
    assert limited.details_truncated and hidden.details_truncated
    assert "Details truncated" in render_text(batch(limited))


def test_record_and_error_input_order_does_not_change_reports() -> None:
    """Concurrent insertion order must not affect deterministic diagnostics."""
    python = snapshot(rows=(record(2, VALUE=1), record(2, VALUE=2)), errors=(error(error_message="A"), error(error_message="B")))
    go = snapshot(rows=(record(2, VALUE=3), record(2, VALUE=4)), errors=(error(error_message="C"), error(error_message="D")))
    shuffled_python = replace(python, records={**python.records, "T3": replace(python.records["T3"], rows=python.records["T3"].rows[::-1])},
                              errors=python.errors[::-1])
    assert render_json(batch(compare_file(123, python, go)), show_values=True) == render_json(
        batch(compare_file(123, shuffled_python, go)), show_values=True)


def test_batch_totals_and_exit_precedence_include_incomplete_pairs() -> None:
    """Account for each selected submission and preserve incomplete precedence."""
    exact = compare_file(1, snapshot(), snapshot())
    accepted = replace(compare_errors((error(column_number="1"),), (error(column_number=None),), rules=(rule(),)), file_id=2)
    different = replace(compare_errors((error(),), ()), file_id=3)
    incomplete = compare_file(4, snapshot(), None)
    report = batch(different, exact, incomplete, accepted)
    data = json.loads(render_json(report))

    assert report.exit_code == data["exit_code"] == 2
    assert data["totals"] == {
        "selected": 4, "compared": 3, "exact_parity": 1, "accepted_error_differences": 1,
        "differences": 1, "not_comparable": 1, "not_comparable_reasons": {"go_output_missing": 1},
    }
    assert [value["file_id"] for value in data["files"]] == [1, 2, 3, 4]
    assert batch(exact, accepted).exit_code == 0
    assert batch(exact, different).exit_code == 1


def test_batch_order_uses_upload_time_then_id() -> None:
    """Display results deterministically in submission order, not input order."""
    earlier = compare_file(2, snapshot(submitted_at=START), snapshot())
    later = compare_file(1, snapshot(submitted_at=START + timedelta(days=1)), snapshot())
    assert [item["file_id"] for item in batch(later, earlier).as_dict()["files"]] == [2, 1]


def test_empty_window_is_not_a_successful_parity_run() -> None:
    """An empty selection has no evidence on which to claim parity."""
    report = batch()
    assert report.exit_code == 2
    assert report.as_dict()["outcome"] == "no_submissions"
    assert report.as_dict()["totals"]["selected"] == report.as_dict()["totals"]["compared"] == 0
    assert "no_submissions" in render_text(report)


def test_report_retains_aware_exclusive_end_and_timezone_in_each_format() -> None:
    """Preserve actual window offsets, including a daylight-saving transition."""
    zone = ZoneInfo("America/New_York")
    selection = ReportSelection(datetime(2026, 3, 8, tzinfo=zone), datetime(2026, 3, 9, tzinfo=zone), zone.key)
    report = batch(selection=selection)
    value = json.loads(render_json(report))["selection"]

    assert value["submitted_from"] == "2026-03-08T00:00:00-05:00"
    assert value["submitted_before"] == "2026-03-09T00:00:00-04:00"
    assert value["start_inclusive"] and value["end_exclusive"]
    assert value["timezone"] == zone.key
    assert value["submitted_from"] in render_text(report)


@pytest.mark.parametrize("options", [
    {}, {"submitted_from": START}, {"submitted_before": END},
    {"submitted_from": START, "submitted_before": START, "timezone_name": "UTC"},
    {"submitted_from": END, "submitted_before": START, "timezone_name": "UTC"},
    {"submitted_from": START.replace(tzinfo=None), "submitted_before": END, "timezone_name": "UTC"},
    {"submitted_from": START, "submitted_before": END},
    {"submitted_from": START, "submitted_before": END, "timezone_name": "UTC", "file_ids": (1,)},
    {"file_ids": (0,)}, {"file_ids": (True,)},
])
def test_invalid_report_selections_are_rejected(options: dict) -> None:
    """Never silently run an all-time, mixed, or ambiguous date selection."""
    with pytest.raises(ValueError):
        ReportSelection(**options)


def test_explicit_ids_are_deduplicated_without_allowing_duplicate_batch_results() -> None:
    """Selector deduplication must not double-count a submission's results."""
    selection = ReportSelection(file_ids=(3, 1, 3))
    assert selection.as_dict() == {"mode": "file_ids", "file_ids": [1, 3]}
    result = compare_file(123, snapshot(), snapshot())
    with pytest.raises(ValueError, match="exactly once"):
        batch(result, result)


@pytest.mark.parametrize("timing", [
    ParseTiming(), ParseTiming(START, None), ParseTiming(END, START),
    ParseTiming(START.replace(tzinfo=None), END),
])
def test_unavailable_timings_never_change_parity(timing: ParseTiming) -> None:
    """Missing timing evidence is unavailable rather than a parity difference."""
    result = compare_file(123, snapshot(timing=timing), snapshot())
    assert result.outcome == Outcome.EXACT
    assert result.timing["python"] is None


def test_valid_timing_is_labeled_as_lifecycle_wall_clock_not_cpu_or_rss() -> None:
    """Describe measured boundaries without overstating performance evidence."""
    result = compare_file(123, snapshot(timing=ParseTiming(START, START + timedelta(seconds=2))), snapshot())
    assert result.outcome == Outcome.EXACT
    assert result.timing["python"]["elapsed_seconds"] == 2
    assert result.timing["python"]["measurement"] == "lifecycle_wall_clock_including_finalization"


@pytest.mark.parametrize("options", [{"file_id": 0}, {"file_id": True}, {"detail_limit": -1}, {"detail_limit": True}])
def test_invalid_comparison_options_fail_before_payload_comparison(options: dict) -> None:
    """Reject unsafe identifiers or diagnostic limits at the API boundary."""
    with pytest.raises(ValueError):
        compare_file(python=snapshot(), go=snapshot(), **{"file_id": 123, **options})


def test_unsupported_non_json_values_are_rejected_without_echoing_payloads() -> None:
    """Unsupported values produce a safe validation error, not a raw dump."""
    with pytest.raises(ValueError, match="JSON-compatible"):
        compare_file(123, snapshot(rows=(record(VALUE={SENSITIVE}),)), snapshot(rows=(record(),)))


@pytest.mark.parametrize("value", [float("nan"), float("inf"), float("-inf")])
def test_nonfinite_values_cannot_silently_become_json_comparison_keys(value: float) -> None:
    """Reject non-JSON numeric payloads rather than producing misleading matches."""
    with pytest.raises(ValueError):
        compare_file(123, snapshot(rows=(record(VALUE=value),)), snapshot(rows=(record(),)))
