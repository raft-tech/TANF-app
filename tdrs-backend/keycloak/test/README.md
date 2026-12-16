# Keycloak image build and security evidence

The user removed the automated smoke-test requirement on 2026-11-03.
This directory retains local build/version/provenance and security tooling, not
startup/import smoke tests. Phase 2 candidates are not approved releases.

## Prerequisites and commands

From the repository root, use Docker with Buildx, Task, and Python 3.10+.
The unchanged image requires linux/amd64 execution (emulated on Apple Silicon)
because it downloads amd64-only utilities. No ARM64 baseline is established.
Candidate builds use native architecture DHI packages and support both platforms.
Authenticate with `docker login dhi.io` before building. A read-only Docker access
token is sufficient; never put tokens into build arguments or checked-in files.

```bash
# Retain the existing baseline: do not rebuild that tag from the migrated Dockerfile.
BUILDX_BUILDER=colima task keycloak:build IMAGE_REF=tdp-keycloak:dhi-candidate-amd64 PLATFORM=linux/amd64
BUILDX_BUILDER=colima task keycloak:build IMAGE_REF=tdp-keycloak:dhi-candidate-arm64 PLATFORM=linux/arm64
task keycloak:scan IMAGE_REF=tdp-keycloak:baseline PLATFORM=linux/amd64
task keycloak:scan IMAGE_REF=tdp-keycloak:dhi-candidate-amd64 PLATFORM=linux/amd64
task keycloak:scan IMAGE_REF=tdp-keycloak:dhi-candidate-arm64 PLATFORM=linux/arm64
task backend-pytest PYTEST_ARGS="keycloak/test/ tdpservice/users/test/test_keycloak_realm_config.py -v"
task backend-lint
task keycloak:lint
bash -n tdrs-backend/keycloak/test/build.sh
git diff --check
```

Run pytest with the repository `test` skill's separate tmux pane and lint with
the `lint` skill. The existing backend test/lint tasks call `backend-up`;
review that side effect before rerunning them.

On Colima, confirm available VM disk space with `colima ssh -- df -h /`.
If a stale custom Buildx builder fails while the built-in `colima` builder is
healthy, select it for just this build without changing the user's default:

```bash
BUILDX_BUILDER=colima task keycloak:build IMAGE_REF=tdp-keycloak:baseline PLATFORM=linux/amd64
```

`keycloak:build` loads a local image, never pushes it, and saves its build log
and Buildx metadata (including resolved donor references where exposed by the
builder) under ignored `test/results/build-*`. It reports the source commit,
production-file diff, immutable local ID, platform, actual server/Java/nginx/
jq versions, and config-cli artifact manifest. Retain the image and these
local artifacts; do not rebuild the baseline after migrating the Dockerfile.

## Verification boundary

A successful image build, version report, or backend regression run does not
prove successful startup, realm imports, authentication, persistence, supervision,
or Cloud.gov compatibility. Runtime and real Login.gov/AMS checks are deferred to
separately authorized integration/manual verification, not reported as passed.

The build wrapper removes only its own version-inspection container. Build
evidence and the baseline image are deliberately retained for comparison.

## Candidate checks and security gate

All external Dockerfile stages are version/digest-pinned DHI Debian 13 images.
The final non-dev Keycloak runtime retains Java 21, CA trust, and its existing
libraries/loader. Only missing shared libraries are copied from the compatible
assembly stage; libc is never transplanted. The final user is `65532:65532`.
`runtime-packages.lock` pins jq and its package dependency versions; APT
verifies package hashes against signed repository metadata. Packages are fetched
from DHI's signed Debian repository; future unavailable pins must fail, not float.
Config-cli remains a separate tool, outside the server provider directory.
Config-cli is built from upstream revision
`90c97fc0f8968286400be7bcb27f8165581003f2` with `config-cli-security.diff`:
6.5.1-tdp-security.1, Spring Boot 3.5.16, Spring Framework 6.2.19, Jackson 2
BOM 2.21.8 and Jackson 3 BOM 3.2.4. The patch also removes an upstream duplicate
SnakeYAML declaration rejected by Maven 3.10. The pinned DHI Maven/JDK 21 builder
runs 21 focused Java unit tests; no integration tests or Docker socket are used.
The generated SHA256, patched POM, source revision, dependency patch, and Surefire
reports are exported to each build's `config-cli-evidence/` directory. The JAR
and its checksum are checked against the final image. The upstream Keycloak
26.5.5 client/normalization pairing is retained: live compatibility with the
26.8.1 server is **not established**.

Curl and its dependency closure are removed. Readiness uses a bounded loopback
HTTP helper (3-second overall timeout, 2-second status-line timeout, HTTP/1.0 or
1.1 status 200 only). Fourteen unit cases use synthetic peers, not a real server.

Build checks execute binaries offline on the requested architecture, verify the
JAR/copied-file hashes, required utilities, non-root UID/writable paths, absence
of package/build tools, and nginx configuration syntax. They do not start servers.
Package inventory and copied-file checksums are retained under
`/usr/share/keycloak-image/`; `assembly-packages.tsv` describes the assembly stage,
not an assertion that all its packages are included in the final image.

`keycloak:scan` pins Trivy 0.76.1 by digest and scans an archive of the resolved
local image ID without a Docker socket mount. It checks the platform before
scanning and retains image metadata/archive, full OS/Java vulnerability JSON,
CycloneDX SBOM, scanner/database timestamps, and logs under ignored `results/scan-*`.
Database downloads are shared in ignored `results/trivy-cache`; each completed
scan retains its own database metadata. Avoid concurrent scans against that cache.
**Any unresolved Critical or High finding fails the gate.** Raw Trivy scans use
no unfixed/VEX/ignore filtering. An explicit local applicability policy assesses
only three exact CVE/package/version pairs against the same immutable image's
configuration and exported filesystem. It retains separate `assessment.json`
and image/package-scoped `vex.json`, never rewrites `scan.json`, and prints every
not-affected decision. See [TRIAGE.md](TRIAGE.md) for the evidence, enforced
privilege boundary, and unsupported deployment overrides. The VEX is TDP-authored
and unsigned, not a vendor attestation. Missing or changed evidence fails closed.
Review coverage in each report: unmanaged baseline binaries may not be
identified by package scanning, so baseline counts are not exhaustive.
No release acceptance can be inferred from DHI branding or a successful build.

## Cloud.gov inheritable-capability compatibility — 2026-12-16

The deployed AMD64 image (`sha256:1b35e22c619dd3723820ee1e77840a92e1b496c6c1fb6a39d4403a69cc9a9066`)
crashed at the runtime guard before Keycloak started. An explicitly authorized,
read-only diagnostic task, `kc-security-diagnostic-20261216` (task 18 on
`keycloak-dev`), reproduced the guard failure with all four UIDs equal to 65532,
`CapInh=00000000a80425fb`, and zero `CapPrm`, `CapEff`, and `CapAmb`.

The guard now distinguishes an inheritable-only set from usable privileges.
It still rejects root/mismatched UIDs, malformed/missing required fields, and
nonzero permitted/effective/ambient sets. The image assessment still forbids
set-ID files and file-capability attributes; without these escalation paths,
an inheritable-only set cannot grant privileges. The ACL rationale is updated
in [TRIAGE.md](TRIAGE.md), without broadening CVE/package/version scopes.

The captured status reproduces the old rejection in unit tests. After the fix,
all **75 focused tests pass, 0 failed/skipped**, with Flake8, ShellCheck, and Bash
syntax checks passing. Tests ran on the host in an isolated Python environment
because Colima was stopped; output is in `results/cloudgov-inheritable-after.log`.

This source fix requires a new image build, scan, publication, and dev deployment.
The old published image is unchanged, and successful Cloud.gov startup/import
and frontend login/logout are not yet established.

## Latest applicability-enforced candidates — 2026-12-11

Keycloak **26.8.2**, Temurin **21.0.13.1+2-LTS**, nginx **1.30.6**, jq **1.8.2**,
and config-cli **6.5.1-tdp-security.1** build and pass offline checks on both
platforms. Both security gates pass with **0 unresolved Critical / 0 unresolved
High**. Raw reports retain **0 Critical / 3 High / 31 Medium / 29 Low / 3 Unknown**;
the same three exact CVE/package/version applicability rules apply, unchanged.

| Platform | Local immutable image ID (SHA256) | Build evidence | Scan/assessment/VEX evidence |
| --- | --- | --- | --- |
| arm64 | `5eab641f84fde93b5a48c4704d6281cac8492ac8e5c86c0d8847bd51f2d3a55f` | `results/build-20261211T173010Z-99965` | `results/scan-20261211T173445Z-2146` |
| amd64 (emulated) | `e8eab38012dbb13aad7e4bb0d5393fb14204ea9b9e63c49f09cb9dc18ec7598f` | `results/build-20261211T173011Z-99977` | `results/scan-20261211T173454Z-2250` |

The new base symlinks `/opt/keycloak` to `/usr/share/keycloak`. Image assembly
uses a trailing slash so recursive ownership reaches that target. The assessment
recognizes only this exact symlink with a trusted owner, validates its target and
ancestors as protected directories, and still byte-matches the startup scripts.
The regression test failed before the checker fix; afterward, **60 focused Python
tests passed, 0 failed/skipped in 3.27s** (`results/symlink-tests-after.log`).
Targeted Flake8 and Keycloak shell lint/syntax checks pass.

These are local-only candidates, not release acceptance. Manual startup/import,
login/logout, and restart verification for **26.8.2** remain pending. No automated
container smoke suite was added; no running services were replaced, and nothing
was published or deployed.

## Historical applicability-enforced candidates — 2026-11-03

Both local builds/offline checks pass; both security gates pass with **0 unresolved
Critical / 0 unresolved High**. Raw counts remain **0 Critical / 3 High / 44 Medium
/ 26 Low**. The three High findings receive enforced, image-specific not-affected
determinations, not blanket ignores or claims of patched OS libraries.

| Platform | Local immutable image ID (SHA256) | Build evidence | Scan/assessment/VEX evidence |
| --- | --- | --- | --- |
| arm64 | `a362901556f53a68342c5c83ed9892d1d6281108673cbf8bb668a3000063dc90` | `results/build-20261103T192302Z-52015` | `results/scan-20261103T192653Z-53767` |
| amd64 (emulated) | `55ae717438b52e8935d5241fef62c5830ea8bcedae689f53fd1b082d582942f1` | `results/build-20261103T192302Z-52014` | `results/scan-20261103T192701Z-53983` |

Final targeted tests: **66 passed, 0 failed/skipped, 2 existing Django warnings
in 3.40s**, including 36 new assessment/guard cases. Backend Flake8 and Keycloak
shell lint/syntax checks pass. Logs: `results/applicability-complete-pytest.log`,
`results/applicability-complete-lint.log` (shell), and
`results/applicability-clean-lint.log` (Flake8 rerun after a test indentation fix).
The policy source snapshot and its
SHA256 are retained with each scan and match the executed assessment.

The new runtime guard accepts the default user and rejects root on both images
in offline script checks (`results/guard-root-{arm64,amd64}.log`). It is sourced
into the entrypoint to inspect the original shell, not a child whose exec might
drop the parent's capabilities, and runs before any file operations. Full
startup/import/authentication/Cloud.gov acceptance remains unverified. No smoke
tests, deployment, publication, or Phase 3 work was performed; stop for manual
review. Do not override the guard or introduce privileged executables/mounts and
continue relying on these applicability decisions.

## Historical remediation snapshot — 2026-11-03, before applicability enforcement

**Still blocked:** both final security candidates build and pass offline checks,
but each raw scan reports **0 Critical / 3 High / 44 Medium / 26 Low**. All
remaining blocking reports are OS packages; there are no Java Critical/High
reports. See [TRIAGE.md](TRIAGE.md) for the exact three advisories and why the
authentic vendor VEX was not applied automatically. The zero-Critical/High gate
has not been weakened. No candidate is approved for release.

| Platform | Local immutable image ID (SHA256) | Build evidence | Scan/SBOM evidence |
| --- | --- | --- | --- |
| arm64 | `02680f22bc3ec59b5ef516f085bd2aa112f303fa70e64b6ef3ae63efd74ebef9` | `results/build-20261103T185903Z-44390` | `results/scan-20261103T185934Z-44789` |
| amd64 (emulated) | `91fb627b05a9800d85fd2091e05f934f45342c105b8b19eb5e220ab78e438d96` | `results/build-20261103T185903Z-44391` | `results/scan-20261103T190030Z-45432` |

Actual versions: Keycloak 26.8.1, Temurin Java 21.0.13+9-LTS, nginx 1.30.6,
jq 1.8.2, config-cli 6.5.1-tdp-security.1. Both config-cli JARs and exported
checksums match SHA256
`00c6359800f2f2273ed43ae2b311fb88236916c9cc82bff2fcd0aea881f28f96`.
Each build exports 21 passing focused Java test results. Final pytest:
**30 passed, 0 failed/skipped, 2 existing warnings in 3.44s**; Flake8 and shell
lint passed. An earlier test run exposed an incorrect assumption that one TCP
`recv` returns all headers; the synthetic peer now reads through the header
terminator. The rerun passes without changing the helper's behavior.

Changes remain uncommitted for manual review. No smoke tests, runtime acceptance,
publication, deployment, or Phase 3 work were performed. Existing service images
were not replaced by these candidates. The test/lint tasks' existing `backend-up`
dependency did start supporting Compose services; it is not candidate validation.

## Historical Phase 2 review snapshot — 2026-11-03, before remediation

**Blocked, not accepted:** the approved gate requires zero Critical and High
findings. No smoke tests, publication, deployment, or manual runtime validation
were performed. The baseline tooling is committed at `12c0310f6`; candidate
sources remain uncommitted for manual review.

| Image | Platform | Local immutable ID (SHA256) | Build/offline checks | Critical / High |
| --- | --- | --- | --- | --- |
| Retained baseline | amd64 | `97bb13701e2504588244a092739a3fc18782bc63fc1c5c7554a7d5f2b7380ff7` | Historical build passed; no runtime baseline | 5 / 44 |
| DHI candidate | amd64, emulated | `24ad74e12ac7ad83716b3cb0dafa10f029f59bf6adcec3154773a18d45274dd5` | Passed | 1 / 41 |
| DHI candidate | arm64, native | `97d75a3b6b40f8d395cf775b0a4d8ade114c47585e8fe17715bc9beefd632369` | Passed | 1 / 41 |

Final local build evidence: `results/build-20261103T181935Z-33208` (amd64) and
`results/build-20261103T181932Z-33170` (arm64). Complete scan/SBOM evidence:
`results/scan-20261103T181425Z-30165` (baseline),
`results/scan-20261103T182048Z-33927` (amd64), and
`results/scan-20261103T181959Z-33522` (arm64).
Trivy DB updated 2026-11-03 13:13:42 UTC; Java DB updated 01:08:45 UTC.
Realm regression: **16 passed**, two existing Django deprecation warnings.
Backend Flake8 and `keycloak:lint` passed.

The original candidate Critical finding was `CVE-2026-84939` in the server's FreeMarker
2.3.32 JAR (scanner reports 2.3.35 fixed). High findings include server Java/OS
dependencies and config-cli's Spring/Jackson dependencies. All remain blocking;
none are waived or suppressed. TDP image maintainers must coordinate remediation
with DHI/upstream config-cli maintainers and security reviewers. Next decisions:
authorize investigation of a newer verified server base and/or pinned config-cli
source/dependency rebuild, then rebuild and rescan both architectures. Do not
replace internal server JARs ad hoc or interpret potential vendor-version false
positives as accepted risk without evidence/security disposition.
