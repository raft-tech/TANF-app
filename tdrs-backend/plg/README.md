# TDP PLG Stack
Before attempting to deploy the PLG stack or an postgres exporter you MUST have access to the production space in cloud.gov.

## Deploying PLG
Before deploying the PLG stack you must have the `ADMIN_EMAILS` and `DEV_EMAILS` variables defined in your shell environment. The variables should be a comma separated string of emails, eg: `ADMIN_EMAILS="email1@email.com, email2@email.com, email3@email.com"` and `DEV_EMAILS="email4@email.com, email5@email.com, email6@email.com"`.

Once both of the above items have been confirmed, you can target the production environment with the CF CLI and run the command below.

```
./deploy.sh -a -d tdp-db-prod
```

The command will deploy the entire PLG stack to the production environment and setup all appropriate network policies and routes.

### Knowledge Center availability

The PLG deployment includes a Blackbox Exporter on the private
`knowledge-center-probe.apps.internal` route. Prometheus probes the Knowledge
Center home page every 30 seconds. A successful check requires a final HTTPS
2xx response with the Knowledge Center page title. The legacy URL check follows
the redirect after the [route handoff](../../product-updates/README.md#legacy-url-handoff).

`KnowledgeCenterCheckFailed` fires after two minutes of failed checks, including
when Prometheus cannot scrape the exporter. Alertmanager uses the existing
`guest-ofa-tdp-alerts` Mattermost channel for production and `tdp-dev-alerts` for
other environments. Notifications include the environment and URL. Both
channels also receive recovery notifications. Use the existing
`MATTERMOST_WEBHOOK_URL` and `DEV_MATTERMOST_WEBHOOK_URL` deployment secrets.

#### Enable `/help` monitoring

The legacy URL for the shared `tdp-project-updates` app is enabled by default.
After each frontend deploys `/help`, verify that its `/help/knowledge-center/`
URL serves the Knowledge Center from the probe app. Set that target's `enabled`
label to `'true'` in
[knowledge-center-targets.yml](prometheus/knowledge-center-targets.yml).

Keep the legacy target enabled through the route handoff to verify that old
links work. The probe app needs HTTPS egress to the configured frontend hosts,
subject to the existing frontend allowlists.

Before enabling a protected frontend, set the existing non-production Basic
Auth credentials on `knowledge-center-probe` in `tanf-prod`. Use the same
credentials as the frontend deployment and repeat this when they rotate.

```bash
cf set-env knowledge-center-probe FRONTEND_BASIC_AUTH_USERNAME "$FRONTEND_BASIC_AUTH_USERNAME"
cf set-env knowledge-center-probe FRONTEND_BASIC_AUTH_PASSWORD "$FRONTEND_BASIC_AUTH_PASSWORD"
cf restart knowledge-center-probe
```

From a Prometheus app shell, verify that the candidate URL returns
`probe_success 1`. Use `knowledge_center_https` for the production URL.

```bash
curl -fsSG http://knowledge-center-probe.apps.internal:8080/probe \
  --data-urlencode 'module=knowledge_center_https_basic_auth' \
  --data-urlencode 'target=https://develop.tanfdata.acf.hhs.gov/help/knowledge-center/'
```

After enabling targets, run the PLG deployment above or roll Prometheus from
the `prometheus` directory with `cf push --no-route -f manifest.yml -t 180 --strategy rolling`.
Verify `probe_success{job="knowledge-center"}` for each enabled URL in Grafana's
Prometheus data source. For a failure, compare `probe_http_status_code` and
`up{job="knowledge-center"}` to distinguish an HTTP error from a failed scrape.

Run the configuration and alert checks from `tdrs-backend/plg`.

```bash
blackbox_exporter --config.check --config.file=blackbox-exporter/blackbox.yml
promtool check config prometheus/prometheus.yml
promtool test rules prometheus/knowledge-center.test.yml
amtool config routes test --config.file=alertmanager/alertmanager.yml --verify.receivers=mattermost \
  alertname=KnowledgeCenterCheckFailed env=production severity=WARNING
amtool config routes test --config.file=alertmanager/alertmanager.yml --verify.receivers=dev-mattermost \
  alertname=KnowledgeCenterCheckFailed env=staging severity=WARNING
```

## Celery exporter and alert rollout

The Cloud.gov Celery app builds the exporter from `tdpservice/celery_exporter.py`
with the app's Python version and `Pipfile.lock`. It uses the Celery broker
database for that environment and verifies the Redis certificate and hostname
with the container's trusted CA store. The launcher starts serving port 9808
after subscribing to task events and taking its first broker sample. It refreshes
queue metrics every 15 seconds, exits if sampling stalls for 45 seconds, and
restarts after a 10-second delay. The logs report readiness and failure categories
without the broker URL or event payloads.

The expected queues are the worker's `CELERY_WORKER_QUEUES` list when set,
otherwise `CELERY_TASK_DEFAULT_QUEUE` (the app suffix in Cloud.gov and `celery`
locally), plus `CELERY_LIFECYCLE_QUEUE` (default `lifecycle`). The Go parser has
its own monitoring. A successful sample publishes a count for every expected
queue, including idle queues and queues with zero responding workers.

| Alert | Firing condition | Repeat interval |
| --- | --- | --- |
| `CeleryExporterUnavailable` | Prometheus cannot scrape the exporter for 2 minutes | 1 hour in TDP Dev Alerts |
| `CeleryWorkerDown` | A successful scrape reports zero responding workers on an expected queue for 10 minutes | 1 hour in TDP Dev Alerts |
| `CeleryWorkerMetricsMissing` | Scrapes succeed for 5 minutes with no expected queues or with a missing count for an expected queue | 1 hour in TDP Dev Alerts |
| `LowScrapeAvailability24h` | The fraction of successful scrapes over the preceding 24 hours stays below 95% for 30 minutes | 48 hours in TDP Dev Alerts and dev email |

Production Celery outages have `ERROR` severity and follow the existing admin
email, OFA Mattermost, and dev email routes with five-minute reminders. The
30-second initial group wait and resolved notifications apply to the new routes.
The 24-hour warning can remain active after scrapes recover until earlier failed
scrapes age out. After a Prometheus push, check how much history is available to
the rule. The Cloud.gov Prometheus app stores its rule-evaluation history on
ephemeral disk, and a partial window can fall below 95% sooner.

### Before rollout

For each affected environment, correlate evidence at the same UTC timestamp.
Use the production space to forward the internal Prometheus API over SSH.

```bash
cf target -o hhs-acf-ofa -s tanf-prod
cf ssh prometheus -N -L 127.0.0.1:19090:127.0.0.1:8080
```

Use another terminal with the corresponding job name.

```bash
job=tdp-celery-develop
curl -fsS 'http://127.0.0.1:19090/api/v1/targets?state=active' |
  jq --arg job "$job" '.data.activeTargets[] | select(.labels.job == $job) |
    {labels, health, lastError, lastScrape}'
curl -fsSG http://127.0.0.1:19090/api/v1/query \
  --data-urlencode "query=ALERTS{job=\"$job\",alertstate=\"firing\"}" | jq '.data.result'
```

In the Celery app's space, record app health, `SENTRY_RELEASE`, the current
Cloud.gov revision from `cf revisions "$job"` when available, and the exporter
artifact checksum. Use the shell launcher to load the staged Python environment
for a separate worker check.

```bash
cf target -o hhs-acf-ofa -s tanf-staging
cf app "$job"
cf revisions "$job"
cf ssh "$job" -T -c '
  cd /home/vcap/app || exit 1
  printf "release=%s\n" "${SENTRY_RELEASE:-unknown}"
  for file in celery-exporter tdpservice/celery_exporter.py Pipfile.lock; do
    if [ -f "$file" ]; then sha256sum "$file"; fi
  done
  pgrep -f "[c]elery-exporter|[t]dpservice[.]celery_exporter" || true
'
cf ssh "$job" -T -c "/tmp/lifecycle/launcher /home/vcap/app 'celery -A tdpservice.settings inspect --timeout=5 ping' '{}'"
cf ssh "$job" -T -c "/tmp/lifecycle/launcher /home/vcap/app 'celery -A tdpservice.settings inspect --timeout=5 active_queues' '{}'"
cf logs "$job" --recent |
  grep -E 'unknown encoding: idna|Celery exporter (ready on port|stopped \(|exited \(status)'
```

Correlate the process status and worker responses with the recent exporter logs
and target's `lastError`. Record whether the deployed artifact reproduces
`unknown encoding: idna` and whether there is a separate TLS, network-policy,
DNS or scrape issue. Retain only sanitized log lines. Capture the current
Celery, Prometheus and Alertmanager revisions or source commits before pushing.
[Cloud.gov SSH documentation](https://docs.cloud.gov/platform/management/using-ssh/).

### Deploy and observe

1. Run the repository's Celery application deploy job with the target
   environment's usual credentials and variables. The equivalent component-only
   command from the repository root is shown for `develop`; use the matching
   space and app arguments for each rollout.

   ```bash
   cf target -o hhs-acf-ofa -s tanf-staging
   bash scripts/deploy-backend.sh rolling develop tdp-backend-develop tanf-staging celery
   ```

   Validate dev and staging against their bound Redis. Forward the app's
   exporter port and check readiness with
   `curl -fsS http://127.0.0.1:19808/metrics` after running
   `cf ssh "$job" -N -L 127.0.0.1:19808:127.0.0.1:9808`. Verify the ready log,
   expected queue series and positive worker counts. Process a normal test
   submission in the approved test environment and verify that its Celery
   received/succeeded counters and runtime samples advance. Compare with worker
   replies and the Prometheus target's health. Record the new release, exporter
   and lockfile checksums. Roll out to the remaining configured scrape targets
   before switching the shared Prometheus rules, which expect the new metrics.
2. Deploy **Alertmanager** from its component directory in `tanf-prod`. Use
   the existing deployment secrets for the rendered configuration. Both
   historical alert names route at the updated cadence during the transition.

   ```bash
   cf target -o hhs-acf-ofa -s tanf-prod
   (
     set -e
     umask 077
     cd tdrs-backend/plg/alertmanager
     test ! -e alertmanager.prod.yml
     : "${SENDGRID_API_KEY:?}" "${ADMIN_EMAILS:?}" "${DEV_EMAILS:?}" \
       "${MATTERMOST_WEBHOOK_URL:?}" "${DEV_MATTERMOST_WEBHOOK_URL:?}"
     trap 'rm -f alertmanager.prod.yml' EXIT
     yq '
       .global.smtp_auth_password = strenv(SENDGRID_API_KEY) |
       .global.slack_api_url = strenv(MATTERMOST_WEBHOOK_URL) |
       (.receivers[] | select(.name == "admin-team-emails") | .email_configs[0].to) = strenv(ADMIN_EMAILS) |
       (.receivers[] | select(.name == "dev-team-emails") | .email_configs[0].to) = strenv(DEV_EMAILS) |
       (.receivers[] | select(.name == "dev-mattermost") | .slack_configs[0].api_url) = strenv(DEV_MATTERMOST_WEBHOOK_URL)
     ' alertmanager.yml > alertmanager.prod.yml
     amtool check-config alertmanager.prod.yml
     cf push alertmanager --no-route -f manifest.yml -t 180 --strategy rolling
     cf map-route alertmanager apps.internal --hostname alertmanager
   )
   ```

3. Deploy **Prometheus** separately, keeping its internal route and port 9808
   network policies to the Celery apps.

   ```bash
   cf target -o hhs-acf-ofa -s tanf-prod
   (
     set -e
     cd tdrs-backend/plg/prometheus
     promtool check config prometheus.yml
     cf push prometheus --no-route -f manifest.yml -t 180 --strategy rolling
     cf map-route prometheus apps.internal --hostname prometheus
   )
   ```

4. Verify the new Prometheus rules and target health after the push. Compare
   firing and resolved notifications with the rule states in the lower
   environments. Track worker replies and task counters during the observation
   window. Collect at least 24 hours of post-push scrape history before
   evaluating the historical warning, and confirm the reminder schedule against
   the deployed Alertmanager configuration and any actual notification history.

### Roll back a component

Use `cf rollback APP --version VERSION` in the app's space when the recorded
revision is available. Otherwise, use the targeted deploy commands above from
the recorded source checkout, rendering the previous Alertmanager template
with the deployment secrets. Roll back the Prometheus rules before restoring a
Celery release that predates `celery_expected_queue`. Keep the Alertmanager
configuration compatible with the Prometheus alert names during the transition.
Verify the restored revision, checksums, target health, worker responses and
notification routes. A previous Celery release that downloaded the standalone
asset at startup can reproduce the original exporter failure.

### Run the regression checks

```bash
bash tdrs-backend/plg/test-alerts.sh
cd tdrs-backend
pipenv run python -m pytest plg/test -o addopts=
```

The alert checks use Prometheus 2.54.1 and Alertmanager 0.27.0 through local
binaries or Docker. They evaluate rules and routes without delivering
notifications. The isolated exporter tests use `redis-server` and `openssl`
on the test host for broker interruptions, process restart and TLS verification.

## Deploying a Postgres Exporter
Before deploying a postgres exporter, you need to acquire the AWS RDS database URI for the RDS instance in the environment you are deploying the exporter to.

```
cf env <BACKEND_APP>
```

From the output of this command find the `VCAP_SERVICES` variable. Within this variable is a JSON list of services the app you provided is bound to. Find the `aws-rds` key and copy the `uri` value to your clipboard from the `credentials` key. Then you can deploy your exporter with the command below.

```
./deploy.sh -p <ENVIRONMENT_NAME> -d <RDS_SERVICE_NAME> -u <DATABASE_URI>
```
where `<ENVIRONMENT_NAME>` MUST be one of `[dev, staging, production]`, and `<DATABASE_URI>` is the uri you just copied from the app's `VCAP_SERVICES` environment variable. This command also handles all of the necessary networking configuration.

## DataFile reporting in Grafana

Use `data_files_datafile_view` for submission metadata with readable classifications. It exposes the DataFile columns, including `section_id`, plus `section` (the canonical Section name) and `program_type` (its Program code). All submission versions are included.

The view is generated and applied through the existing Grafana SQL pipeline. The database configuration step grants access to the `read_only`, `digit_sensitive`, and `admin_read_only` roles.

```sql
SELECT id, year, quarter, section, program_type, version
FROM data_files_datafile_view;
```

### Custom DIGIT dashboard views

The maintained definitions live in `plg/grafana_views/custom_views/`, separate from the ignored `user_views/` and `admin_views/` generated output:

| View | Purpose |
| --- | --- |
| `latest_tanf_exiters_view_prod` | FRA Work Outcomes records from the highest-version file per STT, canonical section, fiscal year, and quarter, starting in 2025. Includes raw SSNs and invalid/duplicate flags. |
| `mr_record_counts_by_tableview` | Record and distinct-case counts by source view, reporting period, and STT across TANF, SSP, Tribal TANF, and FRA. Case counts are NULL for aggregate/stratum records and FRA. |
| `stt_section_to_type_mapping` | Catalog of program, section label, STT type, region, record type, and source view. This is reporting metadata, not participation eligibility. |

The exiter definition joins `data_files_datafile.section_id` to `data_files_section`, then joins `section.program_id` to `data_files_program`. `DataFile.program` is a Python property, not a stored SQL column. The readable `section` output uses the canonical name's `varchar(100)` type. Existing dashboard aliases such as `program_type` remain unchanged.

Compatibility details:

- The mapping view's `section_id` is a **text label**, not a canonical foreign-key ID. Its join produces a row per matching STT; STTs sharing a type and region can produce duplicate projected rows. Do not remove these duplicates as incidental cleanup.
- FRA `EXIT_DATE` is an integer. The existing adjacent-duplicate flag uses a numeric difference of 1, not calendar-day arithmetic; the count view uses EXIT_DATE as its reporting period.
- A latest file with no parsed records does not fall back to an older version. Existing SSN validation and duplicate rules are retained, including the original handling of NULL SSNs.

#### Application order and access

The existing `scripts/apply-database-config.sh` deployment step runs migrations, generates user/admin views, applies the SQL, and then provisions reporting roles/users. The shared `apply_grafana_views` loader applies generated user/admin views with `CREATE OR REPLACE`, then drops the three managed custom views in reverse dependency order (counts → mapping → exiter) using `DROP VIEW IF EXISTS ... CASCADE`. It recreates the custom definitions in forward order:

1. Generated user views and helper functions.
2. Generated admin views and helper functions.
3. Custom exiter view.
4. Custom mapping view.
5. Custom counts view, which depends on the generated views and custom exiter view.

All three custom definitions are created in every environment, despite the exiter view's `_prod` suffix. Existing grants remain environment-specific:

| Role | Counts and mapping | Raw exiter view |
| --- | --- | --- |
| `read_only` | Production only | Not granted |
| `digit_sensitive` | All environments | Production only |
| `admin_read_only` | All environments | All environments, through its existing public-schema-wide SELECT grant |

Creating a view does not grant it to PUBLIC. Do not add raw exiters to the ordinary user-view grant list. Local Compose startup applies the SQL but does not provision deployment reporting roles or an application PostgreSQL Grafana datasource.

**Operational policy:** deployment restores only version-controlled view definitions and grants. A successful cascading recreation removes unversioned views or other database objects that depend on these three views, and they are **not automatically restored**. Independent views are not targeted. DIGIT/dashboard owners must be informed of this behavior and submit dependent definitions and required grants for version control if they need to survive deployment. Recreating ordinary views does not delete the underlying submission tables or records.

#### Local application and verification

From the repository root, with backend prerequisites configured:

```bash
task backend-up
python3 tdrs-backend/plg/grafana_views/generate_views.py --all
task backend-exec CMD="runscript apply_grafana_views"
```

The generator uses only the Python standard library. The backend task uses the running container's configured local database. Repeating generation/application is supported, but each successful run drops dependent unversioned objects and resets grants on the three recreated views. Standalone loader runs and local Compose startup do not restore reporting grants; reapply the approved role-provisioning commands separately if using reporting roles locally. Do not run the cloud database-configuration script locally.

Use `task psql` to inspect the installed definitions without exporting sensitive records:

```sql
SELECT to_regclass('public.latest_tanf_exiters_view_prod'),
       to_regclass('public.stt_section_to_type_mapping'),
       to_regclass('public.mr_record_counts_by_tableview');

SELECT program_type, section, record_type, source_table,
       total_record_count, unique_case_count
FROM mr_record_counts_by_tableview
LIMIT 10;
```

Check results against known synthetic submissions and repeat application to confirm unchanged results. Verify actual role access separately where deployment roles are provisioned. Never include real SSNs or credentials in screenshots, logs, or query exports.

#### Failures and recovery

Missing required SQL or SQL errors stop the loader; success is logged only after every definition applies. Custom drops and recreations run in one transaction: a failure restores the prior custom definitions, dependent objects, and their grants. Earlier generated views and migrations are **not** rolled back with that batch. After successful recreation, the deployment's existing role-provisioning step reapplies the managed grants. Nonzero statuses from required setup, migration, generation, application, and role/user commands fail database configuration. Its exit trap stops the owned SSH tunnel and removes only the temporary `.env.ci` it created, preserving the operation's exit status; a pre-existing `.env.ci` is not overwritten. The existing unavailable-backend skip remains unchanged.

Recreation handles missing custom views and incompatible existing output names/types, including the deployed `section_id` → `section` mismatch. It cannot repair an invalid SQL definition after arbitrary future schema changes, or bypass ownership restrictions. For those failures, have an authorized database owner inspect the definition, owners, and dependent objects, correct the SQL or arrange an approved ownership transition, then rerun the normal pipeline. Do not broaden grants to bypass ownership failures.

### Grafana Auth and RBAC Config
Grafana is accessible by any frontend app on a private route to users who have the correct role. The Grafana UI is not be accessible to any user or application unless they are routed to it via a frontend app. Grafana is configured to require user and password authentication. Having the extra layer of authentication is required because the roles defined in Grafana are not in alignment with the roles TDP defines. Assigning users to appropriate role and teams in Grafana allows for least privilege access to any information that Grafana might be able to display.

Grafana has three roles: `Admin`, `Editor`, and `Viewer`. We have also defined two teams (groups) in Grafana: `OFA` and `Raft` and several users. The teams are how we manage least privilege to Grafana's resources. Upon creation, all users are given one of the base roles. All Raft dev user accounts are given read only access (`Viewer`) to Grafana and OFA has a user account(s) associated with each of the roles. All users who are outside of OFA should always be assigned the `Viewer` role to maintain least privilege. All dashboards in Grafana are viewable by team as opposed to individual users/roles. Dashboard permissions are configured per dashboard and each team is given read only access to the appropriate dashboards. The `ofa-admin` user is the only direct user given access to resources. This account is given exclusive admin rights to all of Grafana.

All Grafana administration is handled under the `Administration` drop down in the hamburger menu which is only accessible to `Admin` users. Users can be created, assigned a role, and then associated with a team. As new dashboards are added to Grafana their permissions need to be configured for least privilege by going to Dashboards-><New Dashboard>->Settings->Permissions. The admin can use other dashboard permission configurations to help finish the configuration.

## Feedback report download metadata in Grafana

DIGIT users can query `public.reports_reportfile` through a PostgreSQL datasource in the **DIGIT** organization using the restricted database login `ofa_digit_sensitive`. This login inherits the `digit_sensitive` role, which receives SELECT access through [`scripts/apply-database-config.sh`](../../scripts/apply-database-config.sh) during database configuration. The grant does not add write privileges, extend the ordinary `read_only` role, or create a dashboard, panel, or database view.

`downloaded_at` records the first qualifying Data Analyst GET download for each report-file version, not the last download or a count of downloads. Repeated downloads preserve that timestamp; HEAD requests and downloads by DIGIT, OFA System Admin, or regional staff do not populate it. Tracking occurs before streaming completes, so it is not confirmation of completed delivery. A null timestamp means no qualifying download was recorded: older records were not backfilled, and tracking can fail without blocking delivery.

All report-file versions are available without an automatic latest-version or successful-upload filter. `COUNT(*)` counts report files, not downloads or distinct jurisdictions. The application's computed `downloaded_count` counts distinct non-null STTs with a recorded timestamp; `total_count` counts all distinct non-null STTs associated with that upload. Duplicate files for an STT are not separate jurisdiction downloads. `user_id` identifies the uploader, not the downloader.

In **Explore**, select the restricted PostgreSQL datasource and switch to **Code** to preview report metadata:

```sql
SELECT rf.id, rf.source_id, rf.stt_id, stt.name AS stt_name,
       region.name AS region_name, rf.year, rf.report_type,
       rf.version, rf.date_extracted_on, rf.downloaded_at
FROM public.reports_reportfile AS rf
LEFT JOIN public.stts_stt AS stt ON stt.id = rf.stt_id
LEFT JOIN public.stts_region AS region ON region.id = stt.region_id
ORDER BY rf.id DESC
LIMIT 100;
```

STT and region tables are already accessible to DIGIT. The LEFT JOINs retain report rows with missing STT or region metadata. `source_id` identifies the upload without requiring access to the ungranted `reports_reportsource` table.

### Verify read-only access

Run these checks using the same DIGIT datasource, not an admin datasource:

```sql
SELECT current_user AS database_user, current_database() AS database_name;

SELECT p.privilege,
       has_table_privilege(current_user, 'public.reports_reportfile', p.privilege) AS allowed
FROM (VALUES ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE'),
             ('TRUNCATE'), ('REFERENCES'), ('TRIGGER')) AS p(privilege);
```

Expect the database user to be `ofa_digit_sensitive`, connected to the intended application database, with SELECT allowed and all six other privileges denied. Verify the preview returns expected report metadata, including null timestamps; an empty table is valid but does not demonstrate visibility of populated rows. Do not test destructive statements against shared data. If unexpected privileges appear, ask an authorized database owner to investigate existing grants or role memberships rather than assuming this SELECT grant removes them.

For local verification, Grafana is available at `http://localhost:9400`. Compose startup does not apply the deployment role/user grants, and the checked-in datasource templates do not provision a PostgreSQL datasource. Provision the restricted role/login and a datasource with local credentials if needed; do not use production credentials or run the Cloud.gov deployment script locally. Shared-environment deployment or datasource changes require authorization.
