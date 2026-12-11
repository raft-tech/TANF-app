# Centralized Resource Links

External OFA/ACF coding instructions and reference document URLs are centralized behind stable, public, no-cache HTTP 302 redirect endpoints under `/help/resources/<slug>` served by `tdrs-backend`.

## Where URLs Are Maintained

1. **Runtime overrides (no redeployment required):**
   - Open **Django Admin** -> **Core** -> **Resource Links** (`/admin/core/resourcelink/`).
   - Create or edit the `ResourceLink` entry matching the `slug` and set `url` (or uncheck `is_active` to disable a redirect).
   - Changes take effect immediately without redeploying any service.
   - To populate all default entries into the database for visibility in Django Admin, run:
     ```bash
     python manage.py sync_resource_links
     ```
2. **Code defaults (requires `tdrs-backend` deployment):**
   - Default destinations are defined in [`tdrs-backend/tdpservice/core/resource_links.py`](../../tdrs-backend/tdpservice/core/resource_links.py) (`DEFAULT_RESOURCE_LINKS`).
   - Updating a default URL in `resource_links.py` requires deploying **`tdrs-backend`** only (no `tdrs-frontend`, `tdp-admin`, or `tdp-project-updates` rebuild/deploy is needed). Note that any existing active `ResourceLink` row in the database takes precedence over `DEFAULT_RESOURCE_LINKS`.

## Registered Resource Slugs

| Slug | Path |
| --- | --- |
| `tanf-ssp-coding-instructions` | `/help/resources/tanf-ssp-coding-instructions` |
| `tribal-tanf-coding-instructions` | `/help/resources/tribal-tanf-coding-instructions` |
| `transmission-file-layouts-and-edits` | `/help/resources/transmission-file-layouts-and-edits` |
| `transmission-file-header-trailer-layout` | `/help/resources/transmission-file-header-trailer-layout` |
| `fra-work-outcomes-instructions` | `/help/resources/fra-work-outcomes-instructions` |
| `fra-work-outcomes-example-submission` | `/help/resources/fra-work-outcomes-example-submission` |

## Routing

- `tdrs-frontend` Nginx proxies `/help/resources/*` directly to `tdrs-backend` (`GET`/`HEAD` only, `Cache-Control: no-store, no-cache, must-revalidate, max-age=0`).
- `tdrs-frontend` and `product-updates/knowledge-center` link to `/help/resources/<slug>`.
- `tdp-admin` resolves `${TDP_HELP_URL}resources/<slug>` via `getHelpResourceUrl(slug)`.
- `tdrs-backend` resolves `${FRONTEND_BASE_URL}/help/resources/<slug>` via `help_url("resources/<slug>")`.
