# Keycloak Build-Input Trace

This trace covers the digest-pinned artifact identified in the [inspection summary](keycloak-image-inspection.md). Full methods and machine-readable results are in the [restricted evidence bundle](keycloak-image-inspection.md#restricted-supporting-evidence).

## Local Inputs

There is no broad `COPY .` in this Keycloak build. Its local COPY operations include exactly six realm templates, three shell scripts, and one nginx template. **All ten files match the reviewed checkout byte-for-byte**, and the entire realm-configs file list matches the copied layer. No `.env` or `.env.*` path was found in the inspected layer/archive inventory.

The comparison checkout is `ded1df25d76b62aaad3701144e36f0e4cc54be4d`. References to the reviewed checkout below describe that snapshot, not future source changes.

No Keycloak `.dockerignore` exists in the comparison checkout: explicit COPY inputs restrict included local content. Deployment scripts, local environment files, generated deployment manifests, and database/user exports are not among the TDP-added COPY inputs.

## Operation-to-Artifact Trace

Layer numbers are zero-based. Every layer below was included in the digest-verified scans. Full member paths, recorded build commands, hashes, and resolved dependency digests are in `build-input-trace-RESTRICTED.json` in the evidence bundle.

| Layer | Input / operation | Regular files | Observed result |
| --- | --- | ---: | --- |
| 00 | Inherited UBI root filesystem | 432 | Vendor operating-system files; covered by layer scans and certificate/NSS/account checks. |
| 01 | Inherited Keycloak runtime OS | 2090 | Vendor runtime/packages and trust stores; not the TDP build context. |
| 02 | Inherited Keycloak distribution | 502 | Keycloak 26.8.2, libraries, and assets; dependency archives expanded/scanned. Public Netty probing material documented separately. |
| 03 | Inherited Keycloak account creation | 2 | Only `/etc/group` and `/etc/passwd` changed; service identity, not an application credential export. |
| 04 | nginx stage: COPY binary | 1 | Only `/usr/sbin/nginx` copied from the recorded nginx stage. |
| 05 | nginx stage: COPY selected libraries | 4 | Runtime libraries only; no nginx build-context/configuration directory copied. |
| 06 | UBI stage: COPY libcrypt | 2 | Two libcrypt entries only; no package-manager credentials/context copied. |
| 07 | RUN mkdir/chown | 0 | Directory/ownership setup; no regular-file contents added. |
| 08 | Remote ADD jq | 1 | One executable from the recorded public release URL. |
| 09 | Remote ADD curl | 1 | One executable from the recorded public release URL; key-format marker distinguished from a private key. |
| 10 | Local COPY realm-configs/ | 6 | All realm templates hash-compared with checkout; credential/user records reviewed. |
| 11 | config-cli stage: COPY JAR | 1 | Only the config-cli JAR; nested archives scanned. Public upstream baseline example credentials documented separately. |
| 12 | Local COPY select-realm-config.sh | 1 | Selects/copies a template at runtime; no resolved credential generation during build. |
| 13 | Local COPY normalize-login-gov-key.sh | 1 | Reads/decode-normalizes the runtime Login.gov environment key; copied, not executed during build. |
| 14 | Local COPY nginx.conf | 1 | Reverse-proxy template; hash compared with reviewed source. |
| 15 | Local COPY entrypoint.sh | 1 | Runtime startup/import script; references runtime admin credentials rather than embedding values. |
| 16 | RUN kc.sh build | 4 | Generated Quarkus artifacts, including two JARs; covered by layer/archive scanning. |

## Local File Identity Checks

| Reviewed source input | Included path | SHA-256 comparison |
| --- | --- | --- |
| `tdrs-backend/keycloak/realm-configs/admin-realm-export.dev-local.json` | `/opt/keycloak/realm-configs/admin-realm-export.dev-local.json` | Exact match |
| `tdrs-backend/keycloak/realm-configs/admin-realm-export.prod.json` | `/opt/keycloak/realm-configs/admin-realm-export.prod.json` | Exact match |
| `tdrs-backend/keycloak/realm-configs/admin-realm-export.staging.json` | `/opt/keycloak/realm-configs/admin-realm-export.staging.json` | Exact match |
| `tdrs-backend/keycloak/realm-configs/realm-export.dev-local.json` | `/opt/keycloak/realm-configs/realm-export.dev-local.json` | Exact match |
| `tdrs-backend/keycloak/realm-configs/realm-export.prod.json` | `/opt/keycloak/realm-configs/realm-export.prod.json` | Exact match |
| `tdrs-backend/keycloak/realm-configs/realm-export.staging.json` | `/opt/keycloak/realm-configs/realm-export.staging.json` | Exact match |
| `tdrs-backend/keycloak/select-realm-config.sh` | `/opt/keycloak/select-realm-config.sh` | Exact match |
| `tdrs-backend/keycloak/normalize-login-gov-key.sh` | `/opt/keycloak/normalize-login-gov-key.sh` | Exact match |
| `tdrs-backend/keycloak/nginx.conf` | `/opt/keycloak/nginx.conf.template` | Exact match |
| `tdrs-backend/keycloak/entrypoint.sh` | `/opt/keycloak/entrypoint.sh` | Exact match |

## Build Versus Runtime Secrets

The actual copied realm credential/key fields and startup scripts were reviewed, not just their filenames. They use runtime substitutions and an explicit unused IdP marker. The build copies the startup/import scripts but does not execute them.

The only TDP-added RUN steps in saved history perform directory/ownership setup and `kc.sh build`. The latter produces four artifacts under `/opt/keycloak/lib/quarkus/`: `build-system.properties`, `generated-bytecode.jar`, `quarkus-application.dat`, and `transformed-bytecode.jar`, not resolved realm imports. The build-system property names concern the application/Quarkus name and versions. All four artifacts are included in the recorded checks.

The recorded final environment contains PATH/language/container defaults and database-type, health/metrics, and feature settings—not TDP admin passwords, client-secret values, or the Login.gov private key. The runtime startup path reads those secrets from environment variables.

## Inherited and Downloaded Content

Stage copies bring only the recorded binaries/libraries/JAR, not entire intermediate-stage filesystems. The base-image contents and copied vendor artifacts are covered by the image/archive inspection. This is not an independent rebuild or vendor source-code audit. Resolved dependency digests are retained in the restricted JSON; public upstream probing/example findings are accounted for in the inspection summary rather than classified as leaked TDP operational secrets.

## Conclusion and Boundary

**No embedded TDP operational credentials or human-user credential records were identified in the traced TDP inputs or the documented built-image checks.** The input trace and artifact inspection support the same conclusion. Bundled realm/IdP/routing/service-account configuration is present; its suitability for public disclosure still requires application-owner/security review.

The inspected image uses Keycloak **26.8.2**, while the comparison checkout specifies **26.7.3**. The ten local inputs match, but the original image source commit/build job is not established. This trace follows saved layer history and file contents; it does not certify an identical source Dockerfile, trusted publisher, other package versions, or future builds. Full findings disposition and public-release approval remain pending.
