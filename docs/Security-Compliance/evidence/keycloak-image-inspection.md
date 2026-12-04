# Keycloak Built-Image Inspection

## Result

**No embedded TDP operational credentials or human-user credential records were identified in the traced TDP inputs or the documented built-image checks.** TDP credential/private-key fields contain runtime substitutions rather than resolved credentials. The image does contain public upstream probing/example material, distinguished from TDP secrets below.

Technical collection, automated scanning, and AI-assisted targeted review are complete. **Human findings disposition, approval of configuration disclosure, and security-team approval of public access remain pending.** This record does not authorize a registry visibility change.

## Inspected Artifact

| Identity | Value |
| --- | --- |
| Registry reference | `ghcr.io/raft-tech/keycloak_26:latest` (also tagged `v4.27.1` and `test` when resolved) |
| Index digest | `sha256:73bc4aa76fc8971caa82e02b53a13f2644298e91a68701d51f902f838035c13a` |
| Platform | `linux/amd64` |
| Platform manifest digest | `sha256:ae0cc9b8395012a86c6e3803f96b73571ff4fbaa41915d88245a6e81ff751b0d` |

The digest, not the mutable `latest` tag, defines this review's scope. This is not a clearance of subsequent builds or other package versions.

## Build-Input Review

The [build-input trace](keycloak-build-input-trace.md) maps all 17 layers to inherited content, stage copies, downloaded artifacts, local COPY inputs, and generated build output.

- This Keycloak build uses explicit copies, not `COPY .`. All **10 local inputs**—six realm templates, three scripts, and nginx configuration—match the reviewed checkout byte-for-byte. The entire realm directory matches the six included templates.
- No `.env` or `.env.*` path was found in the inspected layer/archive inventory. There is no Keycloak `.dockerignore`; inclusion is restricted by explicit copies rather than ignore rules.
- Deployment scripts, local environment files, and generated deployment manifests are not among the local COPY inputs.
- TDP-added RUN steps perform directory/ownership setup and Keycloak build-time augmentation, not the runtime realm/credential import. The generated build layer contains four Quarkus artifacts included in the image/archive checks.
- The six realm templates contain runtime credential/private-key placeholders or an explicit unused marker for private-key-JWT authentication. Each template contains one service-account definition and no user credential records; no human-user records were identified in these templates.
- The startup path obtains application credentials and the Login.gov private key from runtime environment variables. The recorded final image environment contains runtime defaults and database-type/health/metrics/feature settings, not those TDP secret values.

## Built-Image Checks

- Inspected a saved, digest-pinned registry artifact, not just source files or a local rebuild. The target image was not executed and no runtime secrets were supplied.
- Verified the index, saved configuration, and all **17 layer digests**. Reviewed every layer's regular-file contents, including files overwritten/deleted by subsequent layers; included configuration, full history, link-target metadata, and attached build provenance.
- Expanded **581 ZIP/JAR archives**, including nested dependencies. The inventory maps **134,613 file/metadata occurrences** to **121,435 unique content objects**. No configured extraction limits or archive errors were encountered.
- Ran **Trivy 0.76.1 secret scanning**, using built-in rules, no custom ignore file, offline scanning, and disabled telemetry. Verified the scanner release checksum and validated detection with a separate synthetic private-key fixture. Both the all-layer/metadata corpus scan and a separate saved-image scan reported **0 detected secrets**.
- Supplemented Trivy with byte-pattern checks and targeted configuration/data review. Those checks produced 24 private-key-marker, 1 credential-URL-shaped, and 62 secret-assignment-shaped matches in the deduplicated corpus; no AWS access-key, GitHub-token, or JWT-shaped matches were found. These are candidate counts, not counts of exposed operational credentials.
- The NSS key database contained **0 private-key records**. The 122 reviewed PEM files contained certificate blocks, not private-key blocks. System account password fields were locked.

## Dependency Findings

One unique parseable private key appears in three compiled Netty dependency classes. All copies match the publicly distributed `PROBING_KEY` in [Netty 4.1.139.Final](https://github.com/netty/netty/blob/netty-4.1.139.Final/handler/src/main/java/io/netty/handler/ssl/SslUtils.java). Upstream code uses it for TLS capability probing. This is public dependency material, not an identified TDP operational key. The remaining detected PEM markers did not yield another parseable PEM private key under the documented extraction/check method.

Other candidates include runtime placeholders, unused markers, upstream code/format strings, JGroups example passwords, and keycloak-config-cli baseline example secret values. The inspected baseline files match their public upstream v6.5.1 resources byte-for-byte. Full candidate locations and comparisons are retained for human review in the restricted evidence.

The default Trivy scans did **not** flag the compiled-class probing key; supplemental checking identified it. Future pre-publication checks must explicitly address archive/binary coverage and findings disposition. A blanket statement that the image contains no private keys or credential-like material would be inaccurate.

## Restricted Supporting Evidence

[Full inspection evidence ZIP — company SharePoint](https://gorafttech.sharepoint.com/:u:/r/sites/TDRSResearchDesign/Shared%20Documents/Dev/dev/ATO/keycloak-inspection-2026-11-16.zip?d=w7d2b2123e4524bb48d3bea738676637b&csf=1&web=1&e=qQugOO)

Company authentication and appropriate SharePoint permissions are required. SharePoint permissions and remote archive contents have not been independently verified by this documentation change.

The uploaded bundle's expected SHA-256 is `22932a4ec9cc360032b97a39eb2da2a0b1342825ae3a6e10faac4b3b79f46ea4`.

The bundle contains machine-readable scan reports/logs, image manifests/configuration/history, layer-integrity checks, file inventories and source/image hash comparisons, supplemental findings, public-upstream comparisons, tool versions, commands, methods, and reproduction scripts. Its `report-checksums.json` records individual report hashes. The full image export and expanded filesystem are excluded from the compact bundle. Raw reports and image contents are not committed to this repository.

## Review Boundary and Remaining Decisions

- Pattern-based checks can miss unrecognized, encoded, encrypted, or obfuscated content. Binaries were searched for the documented byte patterns, not reverse-engineered. This was not a comprehensive PII/DLP assessment or vulnerability scan; runtime containers, volumes, and databases were out of scope.
- The application owner/security team must decide whether bundled realm, IdP, routing, and service-account configuration is appropriate for public disclosure and accept or remediate dependency/example findings.
- The inspected image uses Keycloak **26.8.2**, while the comparison checkout's Dockerfile specifies **26.7.3**. The ten local inputs match exactly, but the original image's TANF-app source commit, trusted signature, and build-job chain of custody were not established. The trace follows saved history and actual bytes, not an assumption of an identical source Dockerfile.
- Historical package versions, other packages/platforms, future builds, separate registry referrers, and exported build caches were not cleared. Package-wide public visibility requires review of every version/artifact that would become downloadable, plus validated future-build checks and publishing restrictions.

See the [migration security-posture analysis](../buildpack-to-docker-migration-security-posture.md#842-repository-review-and-built-image-evidence-status) and [issue #6176](https://github.com/raft-tech/TANF-app/issues/6176) for the broader approval requirements.
