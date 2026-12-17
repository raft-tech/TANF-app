# Local Python / Go Parser Output Comparison

`compare_parser_outputs` compares **current persisted Python production and Go shadow outputs for non-audit TANF Section 1**. It does not upload, parse, reparse, repair, or delete anything. Other sections, SSP, Tribal TANF, Program Audit, and FRA are outside its scope. Passing tooling tests does not mean discrepant parsers are ready for rollout.

## Reproduce The Live Checks

Install Docker, Docker Compose, and `task`. From the repository root, configure `tdrs-backend/.env` from `.env.example` if needed; retain `USE_LOCALSTACK=yes`. Use approved repository fixtures, not production credentials or sensitive submissions.

```bash
task --list
task backend-pytest-go-integration PYTEST_ARGS="-k parser_parity -vv"
```

The task creates/migrates a disposable `tdrs_go_integration_*` database, builds a Go worker, starts separate Go and Django post-parse queues/workers, and removes those resources on exit. The paired helper maps the routing module's `GO_PARSER_QUEUE` to the task's `CELERY_GO_PARSER_QUEUE` and checks the destination **before dispatch**: these settings are not interchangeable by default. Do not substitute `backend-pytest-go-integration-active`, which uses the active database and clears its queue.

The helper persists `go-shadow`, calls actual `queue_parse()` with a shared event ID, and executes the full Python task synchronously. Go reads the same committed source and writes shadow tables; Django performs real Go finalization. Only Python notification/log-upload side effects are stubbed. The comparator then verifies matching completed attempts. Celery result completion alone is insufficient; routing deliberately ignores task results.

Teardown removes tracked production/shadow database artifacts and exact test-owned LocalStack source/report keys, including their versions. If completion is uncertain, fixture deletion is withheld and the task must stop workers before dropping its database; inspect retained test objects before removing them. Never truncate tables, purge shared queues, delete bucket prefixes, or rewrite audit history to make a comparison pass. The comparator performs no cleanup.

Select just the paired medium/rollback corpus, or the independent existing Go-only checks:

```bash
task backend-pytest-go-integration PYTEST_ARGS="-k parser_parity_corpus -vv"
task backend-pytest-go-integration PYTEST_ARGS="-k 'test_go_parse_big_file or test_go_parse_big_s1_file_with_rollback' -vv"
```

The second command is not paired-output proof. Fast engine/CLI tests and relevant regressions run separately:

```bash
task backend-pytest PYTEST_ARGS="tdpservice/parsers/test/ tdpservice/scheduling/test/test_parser_task.py tdpservice/data_files/test/test_submission_lifecycle.py -vv"
task backend-lint
```

## Prepare A New Local Submission For Manual Inspection

The automated suite cleans its data. To retain a pair, use a separate disposable local backend with `task backend-up` and `task backend-migrate`. Confirm Go and Python workers share its database, LocalStack bucket, and intended Go/post-parse queues. Use an existing synthetic local user/STT, not a real submitter.

Open `task backend-shell`. The following **writes and dispatches a new synthetic submission**; this is preparation, not part of the read-only command. Replace the IDs with your synthetic records.

```python
from uuid import uuid4
from django.conf import settings
from django.core.files.base import ContentFile
from tdpservice.data_files.enums import GoParserMode
from tdpservice.data_files.models import DataFile, Section
from tdpservice.data_files.submission_lifecycle import (
    start_datafile_av_scan, complete_datafile_av_scan,
)
from tdpservice.scheduling.parser_task import queue_parse
from tdpservice.stts.models import STT
from tdpservice.users.models import User

assert settings.USE_LOCALSTACK  # Also verify database/worker configuration.
user = User.objects.get(pk="<synthetic-user-uuid>")
stt = STT.objects.get(pk=123)  # Your synthetic STT.
section = Section.objects.get(program__code="TAN", name="Active Case Data")
name = f"parity-{uuid4().hex}.txt"
file = DataFile.create_new_version({
    "user": user, "stt": stt, "section": section,
    "year": 2025, "quarter": "Q1", "is_program_audit": False,
    "original_filename": name, "slug": name, "extension": "txt",
})
file.parser_mode = GoParserMode.GO_SHADOW
file.save(update_fields=["parser_mode"])
file.file.save(name, ContentFile(
    b"HEADER20244A06   TAN1ED\nTRAILER0000000         "
))
event = uuid4()
start_datafile_av_scan(file, event_id=event)
complete_datafile_av_scan(file, "clean", event_id=event)
queue_parse(file.pk, event_id=event)
print(file.pk, file.created_at)
```

Canonical classification is the `Section` relation and its `Program`, not obsolete scalar fields. The empty example is a valid zero-record submission, unlike absent output. For other fixtures use their actual fiscal metadata, not filename guesses.

Routing is durable per file. Changing the global flag does not reroute existing submissions. Do not edit old routes or fabricate completion history. Use a **new** synthetic submission; any reparse must use the supported lifecycle with matching attempt identity.

Wait for production and `ShadowDataFile` to reach `parse_completed` or `parsed_with_errors`, both summaries to be final, production ownership to be released, and matching latest successful parse evidence. Go completion must include Django `post_parse`. Failed/pending attempts, unfinished reparses, or stale/missing history are not comparable even if old rows remain. A technically completed validation rejection is comparable.

## Generate Reports By Upload Window

Use the date containing the new submission's `created_at`, in Django's configured timezone:

```bash
task backend-exec CMD="compare_parser_outputs --submitted-from 2026-12-09 --submitted-before 2026-12-10"
```

Both dates are required. The start is **inclusive**, the end **exclusive**. Each midnight is resolved independently in the configured timezone, printed with offsets. Selection uses production `DataFile.created_at`, not reporting months, fiscal periods, reparse times, or only the newest version. Every in-range version is retained. Results are **current**, not historical snapshots as of the end date.

For targeted investigation repeat IDs **instead of** dates:

```bash
task backend-exec CMD="compare_parser_outputs --datafile-id 123 --datafile-id 456"
```

Save JSON using a non-TTY invocation. Task may remap nonzero statuses; a Docker TTY can merge stderr into stdout:

```bash
docker compose -f tdrs-backend/docker-compose.yml exec -T web \
  python manage.py compare_parser_outputs \
  --submitted-from 2026-12-09 --submitted-before 2026-12-10 \
  --format json > "$HOME/parser-parity-local.json"
```

| Python status / JSON `exit_code` | Meaning |
| --- | --- |
| 0 | At least one comparison; every selected pair is exact or has only explicitly accepted error differences. |
| 1 | Unexpected differences, with no not-comparable pair. |
| 2 | Any not-comparable pair, no submissions, invalid input, or operational failure. |

A completed report is printed before exit 1/2; diagnostics go to stderr. Input/operational failures may produce no JSON. Terminal output needs no color. Review selected, compared, exact, accepted-only, different, and not-comparable totals—not just the matching subset. Date selection excludes unrelated scope but retains every in-scope route: wrong routes, missing shadows, active ownership, and insufficient provenance remain visible. An empty window is `no_submissions`, never successful parity.

## Interpret Findings

- Every persisted T1/T2/T3 field is compared with its type. Null, blank, zero, leading zeroes, and whitespace remain distinct. Generated IDs are excluded, not business values.
- Records are multisets per record type/source line. Two T3 children can share one line: swapping child slots is harmless, duplicate multiplicity is not. Ambiguous residual children remain unmatched rather than receiving invented pairings.
- Summary values remain strict and separate from persisted row counts. Python counts logical records while Go can count physical detail rows; identical persisted children do not excuse a summary difference.
- Active errors compare category, location, message, metadata, and normalized record reference. Deprecated errors are counted separately. No real error allowance ships enabled.
- Error record references must use production TANF tables for Python and shadow TANF tables for Go. A wrong or unsupported table is reported as `error_record_table` before reference normalization and cannot be suppressed by an error policy. File-level errors may have no record reference.
- Start in strict mode. `--known-differences /path/to/reviewed-policy.json` requires scoped literal error signatures, rationale, review reference, and an occurrence budget. Never automatically approve current output. Policies cannot suppress summary or record differences; unrelated errors must still fail.
- `--max-differences 100` limits retained detail per file, not records checked or discrepancy totals. Zero hides details, not failures. Check `details_truncated`.
- Values, filenames/keys, messages, and nested sensitive payloads are redacted by default. `--show-values` warns on stderr and is only for approved local data. Do not publish sensitive reports, parser logs, or screenshots.

### Known-Differences JSON Policies

`--known-differences` means: "We reviewed this specific parser-error difference and accept it within these limits." It does not change either parser, skip an entire error category, or approve differences automatically. The file is a JSON **array of rules**; `[]` enables no allowances. Every rule must contain exactly the eight fields below; missing/unknown fields and duplicate rule IDs are rejected.

For example, suppose both parsers report the same error, but Python stores `column_number` as `"1"` while Go stores it as `null`. A policy for an approved difference could look like:

```json
[
  {
    "rule_id": "ssn_column_representation",
    "rationale": "The team accepts the different column representation for this error.",
    "reference": "REPLACE_WITH_ACTUAL_REVIEW_REFERENCE",
    "program": "TAN",
    "section": 1,
    "python": {
      "error_type": "3",
      "error_message": "Synthetic invalid SSN",
      "field_name": "SSN",
      "column_number": "1"
    },
    "go": {
      "error_type": "3",
      "error_message": "Synthetic invalid SSN",
      "field_name": "SSN",
      "column_number": null
    },
    "max_occurrences": 1
  }
]
```

**This is a synthetic schema example, not an approved policy for a real discrepancy.** Replace the signatures with actual reviewed error properties and supply a genuine decision reference before operational use. The command requires nonempty rationale/reference text but does not independently verify approval.

| Required rule field | Meaning and constraints |
| --- | --- |
| `rule_id` | Unique identifier shown when the rule is used. Must match `[a-z][a-z0-9_-]{0,63}`. |
| `rationale` | Nonempty explanation of why the difference is acceptable. |
| `reference` | Nonempty reference to the review or documented decision. |
| `program` | Must be the stored program code `"TAN"`, not `"TANF"`. |
| `section` | Must be the integer `1`. |
| `python` | Python error selector, or `null` for a Go-only allowance. |
| `go` | Go error selector, or `null` for a Python-only allowance. Both selectors cannot be `null`. |
| `max_occurrences` | Positive integer budget **per rule, per submission**, not per batch. A paired match consumes one occurrence, not two. |

Each non-null selector must include `error_type`, `error_message`, and `field_name`:

- `error_type` must be a string category: `"1"`, `"2"`, `"3"`, `"4"`, or `"7"`.
- `error_message` must be an exact string; `field_name` must be a string or `null`.
- Optional selector fields are `row_number`, `column_number`, `item_number`, `rpt_month_year`, `case_number`, `fields_json`, and `values_json`. Other selector keys are rejected.
- Values match literally with their types: `null`, `""`, `0`, and `"0"` are different. JSON object key order does not matter, but array order and missing versus null members do. There are no wildcards or regular expressions.

**How matching works:** exact errors are matched first and consume no policy budget. For a paired rule, any changed property must be explicitly selected on **both** sides. All other context must match, including record association; source row, case number, reporting month, and error category cannot be relaxed even by selecting different values. In the example, only `column_number` may differ. A changed message or JSON payload would remain unexpected.

With `max_occurrences: 1`, one qualifying pair is accepted in each submission. If a submission has two qualifying pairs, the second remains unexpected unless another applicable rule explicitly accepts it. Setting one selector to `null` instead allows bounded residual errors on only the other side; use a narrowly scoped signature to avoid accepting unrelated errors.

For local use, save the example as `tdrs-backend/known-differences.json` (available at `/tdpapp/known-differences.json` with the standard backend source mount), then run:

```bash
task backend-exec CMD="compare_parser_outputs --datafile-id 123 --known-differences /tdpapp/known-differences.json"
```

The path must be readable **inside the backend container**. No example policy is installed or enabled by this guide. Keep sensitive policy contents out of source control and shared reports.

Accepted occurrences remain visible in `accepted_rule_counts` and, when retained by the detail limit, `accepted_error_difference` details. A complete report containing only exact matches and accepted error differences exits `0`; the affected file's outcome is `accepted_error_differences`, not `exact_parity`. Unapproved or over-budget differences still fail. Policies cannot suppress identity/readiness failures, summary differences, record-count differences, or record-value differences.

## Safety And Review Limits

### Observed Local Findings (2026-12-09)

These are strict fixture findings, **not approved allowances**:

| Fixture | Persisted records (Python / Go) | Findings |
| --- | --- | --- |
| Valid zero-record example | 0 / 0 | Exact parity; both Accepted. |
| `one_child_t3_file` | T1=1, T3=1 each | Exact parity with absent second segment. |
| `small_tanf_section1.txt` (FY2021/Q1) | T1=5, T2=5, T3=6 each | Summary records-in-file 16 / 15; five error-metadata findings. Category 3 at lines 3/9/12/15; category 2 at line 15. |
| `tanf_section1_blanks.txt` (FY2021/Q1) | T1=1, T2=1, T3=1 each | 23 active errors each, all unmatched in strict mode. |
| `small_correct_file.txt` (FY2021/Q1) | 0 / 0 | Both Rejected; 2 / 3 active errors, metadata and category-4 differences. |
| `t3_file_two_child` (FY2021/Q2) | T3=1 / 2 | **Record/count blocker:** Python reports category 7 at line 3 for a short second segment; Go persists a second child. Status, aggregates, and created-count summaries also differ. |
| `tanf_s1_exact_dup_file` | 0 / 0 | 4 / 6 active errors; metadata and category-4 differences. |
| `ADS.E2J.FTP1.TS06` (FY2022/Q1) | T1=815, T2=882, T3=1376 each | Summary records-in-file 3073 / 2643; 2155 active errors each, 1477 paired metadata findings and 678 unmatched errors per side. |
| `ADS.E2J.NDM1.TS53_fake.rollback.txt` (FY2023/Q2) | 0 / 0 | Both Rejected, one precheck error at line 13609 each; error metadata and both summary-count fields differ. |

The small/rollback precheck/category-3 metadata differences include column/item numbering, field names, `fields_json`, and `values_json`. The small category-2 finding also changes message text. Equal error totals are not error parity. Ambiguous error residuals are intentionally not fuzzily paired.

Sanitized JSON detail excerpt for the small file (values remain redacted):

```json
{
  "kind": "summary_field",
  "section": "summary",
  "fields": ["total_number_of_records_in_file"],
  "count": 1,
  "values_redacted": true
}
```

This terminal-only tool has no UI screenshot requirement; the excerpt and exact reproducible commands provide text review evidence. An authorized release owner must decide whether additional media is needed for the release digest.

### Operational Boundaries

The whole report uses one PostgreSQL repeatable-read, read-only transaction. Nested transactions and unsupported vendors fail closed. It reads existing rows only: no summary recomputation, content-type creation, S3 fetch, dispatch, or workbook generation. Payload reads skip unusable pairs. Stored identity/audit evidence is verified, not source-byte integrity or historical snapshots.

One usable file's full records/errors are loaded at a time; retained details are bounded. Date filtering does **not** guarantee an indexed/cheap query, and broad windows may hold long-lived snapshots. Production access, read-only credentials, workload approval, and secure output handling remain separate requirements.

Timings are matched lifecycle wall-clock, including finalization—not CPU/RSS or fair parser-only speed benchmarks. Python is synchronous in these tests; shared containers and queue startup invalidate speed comparisons. Missing/invalid intervals are unavailable, not evidence of parity.

Before rollout, review all record/count mismatches and unexplained error differences. Regression assertions about observed differences verify the tool, not owner approval of parser behavior. Release-digest/Testing Checklist updates require owner evidence. No follow-on issues are created by this workflow. Stop for manual review and commit; do not deploy or repair parsers as part of comparison.
