# Cloud.gov Identity Transition Plan

- **Audience:** OFA government partners and TANF Data Portal leadership
- **Date:** December 11, 2026
- **Deadline:** March 1, 2027
- **Status:** Proposed; staffing, funding, and policy approval are pending.

## Recommendation

As many members of the development team as possible should acquire PIV cards and GFE laptops. Agency single-sign on through ACF AMS Okta likely requires PIV credentials as well, but is an avenue worth exploring. Where not possible for developers to get PIV cards, name primary and backup PIV holders for troubleshooting and recovery. Keep government release approval process and production-access restricted.

## Why this is needed

Cloud.gov retires its identity provider on **March 1, 2027**. Login.gov sign-in requires a PIV/CAC card, which most team members do not have. Without another access method or automation, routine platform work will depend on PIV holders.

Agency single sign-on may be another option. Confirm eligibility, requirements, and timing with Cloud.gov and the agency identity team (ACF AMS Okta). This likely retains the same PIV requirement. [Retirement notice](https://docs.cloud.gov/news/2026/10/20/decommission-notice-cloud-gov-identity-provider/)

Cloud.gov has confirmed that service accounts will remain available for automation. People cannot use them to sign in manually. Staff-triggered jobs may be allowed; confirm the proposed operations and permissions with Cloud.gov and agency security (ACF Tech), and document their responses. [Service-account rules](https://docs.cloud.gov/platform/services/cloud-gov-service-account/), [deployment guidance](https://docs.cloud.gov/platform/management/continuous-deployment/)

This plan changes platform access by/for developers, not user sign-in for the TANF Data Portal.

## Decisions by December 23

Start eligibility and timing checks now.

| Decision | Questions to resolve |
| --- | --- |
| PIV cards for key staff | Who is eligible? Who sponsors enrollment? How long will it take? What equipment and support are needed? Compare the cost with automation. [USAccess](https://www.gsa.gov/federal-credentialing-services/about-usaccess) |
| Agency single sign-on | Can an existing integration cover the team? Which identities, email domains, and sign-in methods are allowed? When can it be ready? AMS access to the application does not establish platform access. Cloud.gov charges no integration fee, but setup can take weeks. [SSO process](https://docs.cloud.gov/platform/orgs-spaces/sso/) |
| CI permissions | Who can request jobs, change their code, approve production actions, manage secrets, or use API triggers and SSH reruns? Approve and test these controls before adding jobs with platform credentials. |

## Reuse existing tools

The repository documents separate deployment service accounts for dev, staging, and production. Deployments already apply environment variables from CircleCI and manage routes. Health checks are complete and send notifications to Mattermost, where all developers can access them.

Application logs are available only through `cf logs` or the Cloud.gov Logs dashboard. The earlier [Loki log drain attempt (#4996)](https://github.com/raft-tech/TANF-app/issues/4996) was not completed. Revisit it: viewing logs is the most common reason developers need Cloud.gov access.

Check what is deployed, whether credentials work, who has access, and which manual procedures are still needed. Keep government control over production job requests, approvals, and results.

References: [CI workflows](../../.circleci/README.md), [deployment policy](Architecture-Decision-Record/008-deployment-flow.md), [environments](TDP-environments-README.md), [troubleshooting](Failed-Deployment-Troubleshooting.md), and [monitoring](../../tdrs-backend/plg/README.md).

## Candidate automation

Prioritize log access, then select other jobs based on the access decisions. Keep existing health checks and deployments; configuration inspection and scaling are outside the automation scope.

For fixed maintenance commands, consider Cloud Foundry Tasks. These can use existing application service connections, avoiding copies of service credentials in CI. CI can start the task and collect a limited result. [One-off tasks](https://docs.cloud.gov/platform/management/one-off-tasks/)

| Task | Current state and next step | Priority |
| --- | --- | --- |
| Health checks | Complete. Notifications go to Mattermost and are accessible to all developers. Confirm they continue working after the transition. | Complete |
| Logs and metrics | Logs require `cf logs` or the Cloud.gov Logs dashboard. Re-investigate the incomplete [Loki log drain work (#4996)](https://github.com/raft-tech/TANF-app/issues/4996) to provide log access without Cloud.gov sign-in. Limit access and retention appropriately. | High |
| Configuration checks | Available only through `cf e` or the Cloud.gov interface. Keep these manual. | Do not automate |
| Route and network checks | Consider reports that compare current settings with reviewed configuration. | Low |
| Deployments | Implemented in the current workflow. Keep existing release approvals. | Complete |
| Restart and restage | Consider separate jobs with fixed application choices and health checks. Require government approval for production. Scaling is not needed. | Medium |
| Maintenance mode | Routes are already handled by deployment. Maintenance mode remains a candidate, but the government technical lead already handles it. Review the SSH-based script before reuse. | Low |
| Redeploy configuration changes | Environment variables are set in CircleCI and applied on deployment. Consider a job to redeploy an approved release after settings change. Account for migrations or secret rotation in the deployment flow. | Medium |
| Credential rotation | Create a replacement key, update jobs, test it, and revoke the old key. Assign an owner and document PIV recovery. | Before transition |
| Maintenance and backups | Consider fixed maintenance commands and backup checks. Automated backups exist, and manual backups are already handled by the government technical lead. Possibly automate production recovery. | Low |

Use `space-auditor` role for read-only work where possible. `space-deployer` role has SpaceDeveloper permissions. [Account roles](https://docs.cloud.gov/platform/services/cloud-gov-service-account/), [environment API permissions](https://v3-apidocs.cloudfoundry.org/version/3.225.0/index.html#get-environment-for-an-app)

Test monitoring access and notifications after migration:

- Log drains exclude platform audit events and brokered-service logs; arrange separate access. [Log drains](https://docs.cloud.gov/platform/logs/log-drains/)
- Cloud.gov Logs dashboards require platform access. Native alerts support email only, allow `.gov` and `.mil` recipients, and require support to enable sending. Keep the existing Mattermost health notifications accessible to all developers and test delivery after migration. Log access remains a separate gap. [Logs access](https://docs.cloud.gov/platform/logs/), [alerting limits](https://docs.cloud.gov/platform/logs/alerting/)

## Work for PIV holders

Use these controls until a separate automated procedure is approved and tested. Production recovery and major changes can include automation; interactive work requires an accepted personal sign-in method.

| Task | Who handles it |
| --- | --- |
| Interactive SSH or open-ended debugging | A PIV holder performs platform actions with developer help. Do not replace this with an arbitrary-command job. |
| Unfamiliar outages or changes | A PIV holder investigates. Automate repeatable fixes after review. |
| Secrets, sensitive exports, or production data corrections | Authorized staff follow approved procedures. |
| Production database restoration, service deletion, or major infrastructure changes | Government-approved, PIV-holder led work with an impact assessment and recovery plan. Automate tested steps where useful. |
| Org/space access, privileged roles, single sign-on, or initial credentials | Designated administrators, coordinate with Cloud.gov where needed. |
| Failed automation, expired credentials, or compromised accounts | Operators use independent PIV access and the tested credential-rotation procedure. |
| PIV issuance and agency approvals | The government sponsor coordinates with the responsible organization. |

PIV holders need the required platform roles and authorization. They must use their own accounts and keep cards, sessions, and credentials private.

## Job security

Staff use individual organizational accounts to select an approved job and target. The job checks permissions and inputs, runs a fixed operation with stored credentials, verifies the result, and returns only permitted information. Confirm this design with Cloud.gov and agency security (ACF Tech).

- Separate accounts and secrets by environment and purpose. Use read-only access where sufficient. Avoid org-management privileges for routine jobs.
- Treat the ability to edit code that uses production credentials as privileged access. Define who can request, write, review, approve, and manage secrets, including who can bypass controls. Test API triggers, untrusted PRs, fork builds, and SSH reruns.
- Record the requester, approver, ticket, workflow version, commit, run ID, service account, target, time, result, and safe change details. Link runs to platform events. [Audit guidance](https://docs.cloud.gov/platform/compliance/auditing-activity/)
- Restrict reports and logs and follow agency retention rules. Never publish raw `cf env` output, service keys, database URLs, tokens, or private keys.
- Name a credential owner and backup. Passwords expire after 90 days: rotate every 60 days, alert before expiry, and test recovery. Update old instructions to the current procedure. [Credential rules](https://docs.cloud.gov/platform/services/cloud-gov-service-account/)
- Prevent simultaneous changes to the same target. Stop on failure, report partial changes, and escalate.
- Remove departing staff from CI, repositories, approvals, and monitoring. Revoke trigger tokens and rotate credentials they could have obtained.

## Migrate operator accounts

The Login.gov guide says that using the same email transfers org/space roles and removes the original Cloud.gov account. Do not assume both sign-in methods will remain available. [Migration guide](https://docs.cloud.gov/platform/getting-started/login-migration/)

Migrate one operator at a time while another administrator keeps working access. After fresh sign-in, check the email, roles, dashboard, and CLI.

## PIV support coverage

Name primary and backup operators with the skills, roles, equipment, and authority to recover service. Document working hours, reporting-period coverage, absence handoffs, and escalation contacts. Test the backup while the primary is still available.

If automation fails, use the primary operator's independent access and runbook. Escalate to the backup, then the government incident lead or Cloud.gov support. The retired identity provider is unavailable after March 1.

## Readiness review

Before the March 1 transition date, demonstrate that:

1. Every essential task has a tested, approved job or primary and backup PIV operators with a current runbook.
2. Both operators have migrated, checked their roles after fresh sign-in, and can recover access without CI. The backup can act when the primary is absent.
3. Authorized staff can run CircleCI jobs, use monitoring, and receive alerts. Tests show that unauthorized requests fail and unapproved code, triggers, and CircleCI SSH reruns cannot expose production credentials.
4. Automated job outputs protect sensitive data. Records link requests and approvals to service-account actions.
5. Owners, coverage, response and restoration targets, credential schedules, and security review results are documented. Exercises include CI failure and primary-operator absence.

Remaining risks include unavailable PIV staff, CI or monitoring outages, stolen or expired credentials, and incidents the jobs cannot handle. Maintain backup coverage, independent PIV access, protected jobs, secret rotation, and recovery exercises. Agency security officials decide whether authorization or other documentation needs updating.

## Government decisions needed

- Choose the access approach and assign owners.
- Approve CI permissions, jobs, production controls, report and alert access, and support and recovery targets.
- Confirm workflow and migration rules with Cloud.gov. Sponsor selected PIV or SSO work.
