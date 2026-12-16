"""Exercise applicability boundaries without starting application services."""

import copy
import importlib.util
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest


SOURCE = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("assess_scan", SOURCE / "test/assess_scan.py")
POLICY = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(POLICY)


@pytest.fixture
def evidence() -> tuple:
    """Provide a synthetic compliant image, not a claim about a real candidate."""
    vulnerabilities = [
        {"VulnerabilityID": cve, "PkgName": package, "InstalledVersion": version,
         "Severity": "HIGH", "PkgIdentifier": {"PURL": f"pkg:deb/debian/{package}@{version}"}}
        for cve, package, version in POLICY.RULES
    ]
    report = {"Metadata": {"OS": {"Family": "debian", "Name": "13.7"}}, "Results": [
        {"Class": "os-pkgs", "Vulnerabilities": vulnerabilities},
        {"Target": "Java", "Class": "lang-pkgs", "Type": "jar", "Packages": [
            {"Name": "org.keycloak:keycloak-quarkus-server-app", "Version": "26.8.2",
             "FilePath": "opt/keycloak/lib/app/keycloak.jar"},
            {"Name": "de.adorsys.keycloak:keycloak-config-cli", "Version": "6.5.1-tdp-security.1",
             "FilePath": "opt/keycloak/keycloak-config-cli.jar"},
        ]},
    ]}
    image = {"Id": "sha256:fixture", "Os": "linux", "Architecture": "arm64", "Config": {
        "User": "65532:65532", "Entrypoint": ["/opt/keycloak/entrypoint.sh"],
    }}
    packages = "\n\n".join(
        f"Package: {package}\nStatus: install ok installed\nVersion: {version}"
        for _, package, version in POLICY.RULES
    ).encode()
    filesystem = {"names": set(), "privileged": [], "directories": {
        name: (65532, 0o755) for name in (
            "opt", "opt/keycloak", "opt/keycloak/realm-configs", "opt/keycloak/data", "opt/keycloak/data/import",
        )
    }, "contents": {
        "var/lib/dpkg/status": packages,
        "opt/keycloak/entrypoint.sh": (SOURCE / "entrypoint.sh").read_bytes(),
        "opt/keycloak/check-runtime-security.sh": (SOURCE / "check-runtime-security.sh").read_bytes(),
        "opt/keycloak/select-realm-config.sh": (SOURCE / "select-realm-config.sh").read_bytes(),
        "opt/keycloak/normalize-login-gov-key.sh": (SOURCE / "normalize-login-gov-key.sh").read_bytes(),
    }}
    return report, image, filesystem


def write_filesystem(archive: Path, filesystem: dict) -> None:
    """Export synthetic filesystem metadata without dereferencing any links."""
    with tarfile.open(archive, "w") as target:
        for name, (owner, mode) in filesystem["directories"].items():
            member = tarfile.TarInfo(name)
            member.type = tarfile.DIRTYPE
            member.uid = owner
            member.mode = mode
            target.addfile(member)
        for name, (destination, owner) in filesystem.get("symlinks", {}).items():
            member = tarfile.TarInfo(name)
            member.type = tarfile.SYMTYPE
            member.linkname = destination
            member.uid = owner
            target.addfile(member)
        for name, content in filesystem["contents"].items():
            member = tarfile.TarInfo(name)
            member.size = len(content)
            member.mode = 0o755
            target.addfile(member, io.BytesIO(content))


@pytest.mark.parametrize("unsafe", [
    None, "destination", "link-owner", "opt", "usr", "usr/share", "usr/share/keycloak",
    "usr/share/keycloak/data/import", "nested-link", "changed-script",
])
def test_linked_keycloak_layout_requires_trusted_target_and_scripts(
    evidence: tuple, tmp_path: Path, unsafe: str | None,
) -> None:
    """Accept only the reviewed DHI link, with protected ancestors and byte-matched scripts."""
    report, image, filesystem = evidence
    for group in ("directories", "contents"):
        filesystem[group] = {
            name.replace("opt/keycloak", "usr/share/keycloak", 1): value
            for name, value in filesystem[group].items()
        }
    for package in report["Results"][1]["Packages"]:
        package["FilePath"] = package["FilePath"].replace("opt/keycloak", "usr/share/keycloak", 1)
    filesystem["directories"].update({"usr": (0, 0o755), "usr/share": (0, 0o755)})
    filesystem["symlinks"] = {"opt/keycloak": ("/usr/share/keycloak", 0)}
    if unsafe == "destination":
        filesystem["symlinks"]["opt/keycloak"] = ("/tmp/keycloak", 0)
    elif unsafe == "link-owner":
        filesystem["symlinks"]["opt/keycloak"] = ("/usr/share/keycloak", 1000)
    elif unsafe == "nested-link":
        del filesystem["directories"]["usr/share/keycloak/data"]
        filesystem["symlinks"]["usr/share/keycloak/data"] = ("/tmp/data", 0)
    elif unsafe == "changed-script":
        filesystem["contents"]["usr/share/keycloak/entrypoint.sh"] = b"exit 0"
    elif unsafe:
        filesystem["directories"][unsafe] = (65532, 0o777)
    archive = tmp_path / "rootfs.tar"
    write_filesystem(archive, filesystem)
    result = POLICY.assess(report, image, POLICY.inspect_filesystem(archive), SOURCE)
    assert result["passed"] == (unsafe is None)
    assert result["composition_matches"] == (unsafe is None)
    assert result["raw_counts"] == {"HIGH": 3}
    assert len(result["vex"]["statements"]) == (3 if unsafe is None else 0)


def test_exact_reviewed_findings_have_visible_dispositions(evidence: tuple) -> None:
    """Retain raw counts and attach package/image-scoped reasons for all decisions."""
    report, image, filesystem = evidence
    original = copy.deepcopy(report)
    result = POLICY.assess(report, image, filesystem, SOURCE)
    assert result["passed"]
    assert result["raw_counts"] == {"HIGH": 3}
    assert result["unresolved_counts"] == {}
    assert report == original
    assert len(result["vex"]["statements"]) == 3
    assert all(statement["products"][0]["@id"] == image["Id"] for statement in result["vex"]["statements"])


@pytest.mark.parametrize("container,path,value", [
    ("image", ("Config", "User"), "0:0"),
    ("image", ("Config", "Entrypoint"), ["bash"]),
    ("image", ("Architecture",), "unknown"),
    ("report", ("Metadata", "OS", "Family"), "alpine"),
    ("report", ("Results", 0, "Vulnerabilities", 0, "InstalledVersion"), "unreviewed"),
    ("report", ("Results", 0, "Vulnerabilities", 0, "VulnerabilityID"), "CVE-2099-99999"),
    ("report", ("Results", 0, "Vulnerabilities", 0, "PkgIdentifier", "PURL"), ""),
    ("report", ("Results", 0, "Vulnerabilities", 0, "Severity"), "CRITICAL"),
])
def test_changed_composition_or_unreviewed_finding_blocks(
    evidence: tuple, container: str, path: tuple, value: object,
) -> None:
    """Never let an applicability rule become a blanket CVE ignore."""
    report, image, filesystem = evidence
    target = {"image": image, "report": report}[container]
    for field in path[:-1]:
        target = target[field]
    target[path[-1]] = value
    result = POLICY.assess(report, image, filesystem, SOURCE)
    assert not result["passed"]
    assert result["unresolved_counts"].get("HIGH", 0) + result["unresolved_counts"].get("CRITICAL", 0) >= 1


@pytest.mark.parametrize("filename", [
    "entrypoint.sh", "check-runtime-security.sh", "select-realm-config.sh", "normalize-login-gov-key.sh",
])
def test_changed_startup_scripts_block(evidence: tuple, filename: str) -> None:
    """A stale or missing runtime guard cannot support an ACL disposition."""
    report, image, filesystem = evidence
    filesystem["contents"][f"opt/keycloak/{filename}"] = b"exit 0"
    assert not POLICY.assess(report, image, filesystem, SOURCE)["passed"]


@pytest.mark.parametrize("filename", ["systemd-homed", "systemd-homework", "infocmp", "getfacl", "setfacl"])
def test_reintroduced_executable_blocks(evidence: tuple, filename: str) -> None:
    """Absence checks cover symlinks and files anywhere in the exported image."""
    report, image, filesystem = evidence
    filesystem["names"].add(filename)
    assert not POLICY.assess(report, image, filesystem, SOURCE)["passed"]


def test_reintroduced_package_blocks(evidence: tuple) -> None:
    """Package evidence must agree with vulnerable component absence."""
    report, image, filesystem = evidence
    filesystem["contents"]["var/lib/dpkg/status"] += (
        b"\n\nPackage: ncurses-bin\nStatus: install ok installed\nVersion: 1"
    )
    assert not POLICY.assess(report, image, filesystem, SOURCE)["passed"]


def test_privilege_granting_file_blocks(evidence: tuple) -> None:
    """A set-ID or file-capability helper invalidates the privilege model."""
    report, image, filesystem = evidence
    filesystem["privileged"] = ["usr/bin/su"]
    assert not POLICY.assess(report, image, filesystem, SOURCE)["passed"]


def test_untrusted_realm_directory_blocks(evidence: tuple) -> None:
    """A shared writable import directory invalidates trusted-path reasoning."""
    report, image, filesystem = evidence
    filesystem["directories"]["opt/keycloak/data/import"] = (65532, 0o777)
    assert not POLICY.assess(report, image, filesystem, SOURCE)["passed"]


@pytest.mark.parametrize("unknown_finding", [False, True])
def test_cli_retains_raw_report_and_emits_auditable_outputs(
    evidence: tuple, tmp_path: Path, unknown_finding: bool,
) -> None:
    """Write VEX/assessment separately and fail for any additional High finding."""
    report, image, filesystem = evidence
    if unknown_finding:
        report["Results"][1]["Vulnerabilities"] = [{
            "VulnerabilityID": "CVE-2099-99999", "PkgName": "example", "InstalledVersion": "1", "Severity": "HIGH",
        }]
    raw = json.dumps(report)
    (tmp_path / "scan.json").write_text(raw)
    (tmp_path / "image.json").write_text(json.dumps([image]))
    write_filesystem(tmp_path / "rootfs.tar", filesystem)
    completed = subprocess.run(
        [sys.executable, str(SOURCE / "test/assess_scan.py"), str(tmp_path)],
        capture_output=True, timeout=10, check=False,
    )
    assert completed.returncode == int(unknown_finding)
    assert (tmp_path / "scan.json").read_text() == raw
    assessment = json.loads((tmp_path / "assessment.json").read_text())
    assert assessment["passed"] == (not unknown_finding)
    assert len(json.loads((tmp_path / "vex.json").read_text())["statements"]) == 3


@pytest.mark.parametrize("missing", ["os-pkgs", "jar", "keycloak-quarkus-server-app", "keycloak-config-cli"])
def test_missing_analysis_is_an_error(evidence: tuple, missing: str) -> None:
    """Missing scanner coverage must never be interpreted as zero findings."""
    report, image, filesystem = evidence
    report["Results"] = [r for r in report["Results"] if missing not in (r.get("Class"), r.get("Type"))]
    for result in report["Results"]:
        if result.get("Type") == "jar":
            result["Packages"] = [p for p in result["Packages"] if not p["Name"].endswith(f":{missing}")]
    with pytest.raises(ValueError, match="analysis is missing"):
        POLICY.assess(report, image, filesystem, SOURCE)


@pytest.mark.parametrize("inventory", [None, [], [{"Name": "example:unrelated", "FilePath": "other.jar"}]])
def test_java_result_without_application_inventory_is_an_error(evidence: tuple, inventory: list | None) -> None:
    """A Java result alone cannot prove either required application was analyzed."""
    report, image, filesystem = evidence
    java_result = report["Results"][1]
    java_result.pop("Packages")
    if inventory is not None:
        java_result["Packages"] = inventory
    with pytest.raises(ValueError, match="analysis is missing"):
        POLICY.assess(report, image, filesystem, SOURCE)


@pytest.mark.parametrize("application", [0, 1])
def test_application_package_from_wrong_artifact_is_an_error(evidence: tuple, application: int) -> None:
    """Package names from an unrelated or nested import-tool JAR do not prove server coverage."""
    report, image, filesystem = evidence
    report["Results"][1]["Packages"][application]["FilePath"] = (
        "opt/keycloak/keycloak-config-cli.jar/BOOT-INF/lib/unrelated.jar"
    )
    with pytest.raises(ValueError, match="analysis is missing"):
        POLICY.assess(report, image, filesystem, SOURCE)


@pytest.mark.parametrize("separate_results", [False, True])
def test_both_applications_can_share_or_split_java_results(evidence: tuple, separate_results: bool) -> None:
    """Accept complete package inventories even when neither application has vulnerabilities."""
    report, image, filesystem = evidence
    if separate_results:
        java_result = report["Results"].pop()
        report["Results"].extend(
            {**java_result, "Packages": [package]} for package in java_result["Packages"]
        )
    assert POLICY.assess(report, image, filesystem, SOURCE)["passed"]


@pytest.mark.parametrize("capability", [False, True])
def test_archive_detects_privilege_granting_files(tmp_path: Path, capability: bool) -> None:
    """Recognize mode bits and exported Linux capability extended attributes."""
    archive = tmp_path / "rootfs.tar"
    with tarfile.open(archive, "w") as target:
        member = tarfile.TarInfo("usr/bin/helper")
        member.mode = 0o755 if capability else 0o4755
        if capability:
            member.pax_headers["SCHILY.xattr.security.capability"] = "fixture"
        target.addfile(member, io.BytesIO())
    assert POLICY.inspect_filesystem(archive)["privileged"] == ["usr/bin/helper"]


@pytest.mark.parametrize("field,value,expected", [
    ("Uid", "65532\t65532\t65532\t65532", 0),
    ("Uid", "0\t0\t0\t0", 1),
    ("Uid", "65532\t65532\t0\t65532", 1),
    ("Uid", "malformed", 1),
    ("CapEff", "0000000000000001", 1),
    ("CapPrm", "0000000000000001", 1),
    ("CapInh", "0000000000000000", 0),
    ("CapInh", "00000000a80425fb", 0),
    ("CapInh", "0000000000000001", 0),
    ("CapInh", "not-hex", 1),
    ("CapAmb", "0000000000000001", 1),
    ("CapInh", "missing", 1),
    ("CapPrm", "missing", 1),
    ("CapEff", "missing", 1),
    ("CapAmb", "missing", 1),
])
def test_guard_rejects_privileged_or_incomplete_status(
    tmp_path: Path, field: str, value: str, expected: int,
) -> None:
    """Accept Cloud.gov's inheritable-only set but reject usable privileges or missing evidence."""
    fields = {"Uid": "65532\t65532\t65532\t65532", "CapInh": "00000000a80425fb", **{
        name: "0000000000000000" for name in ("CapEff", "CapPrm", "CapAmb")
    }}
    fields[field] = value
    if value == "missing":
        del fields[field]
    status = tmp_path / "status"
    status.write_text("".join(f"{key}:\t{entry}\n" for key, entry in fields.items()))
    result = subprocess.run(
        ["bash", "-c", 'source "$1"; check_runtime_security "$2"', "_",
         str(SOURCE / "check-runtime-security.sh"), str(status)],
        capture_output=True, timeout=5, check=False,
    )
    assert result.returncode == expected
