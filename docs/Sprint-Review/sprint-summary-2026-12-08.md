# Sprint Summary: Nov 25, 2026 - Dec 8, 2026

## Overview

- Closed Knowledge Center downtime alerting, stuck-file notifications that report the latest actionable submission across fiscal years, and the bug where Redis cache reads could hang requests. ([#6234](https://github.com/raft-tech/TANF-app/issues/6234), [#6142](https://github.com/raft-tech/TANF-app/issues/6142), [#6169](https://github.com/raft-tech/TANF-app/issues/6169))
- Closed the Data Table design, rendering the upload and history sections from STT program participation, the optional notes field for feedback report uploads, and the statistical weights fiscal-year bug fix. ([#6137](https://github.com/raft-tech/TANF-app/issues/6137), [#5376](https://github.com/raft-tech/TANF-app/issues/5376), [#6017](https://github.com/raft-tech/TANF-app/issues/6017), [#6143](https://github.com/raft-tech/TANF-app/issues/6143))
- The canonical testing policy and the agent test-authoring guidance were closed shortly after the sprint ended. ([#6195](https://github.com/raft-tech/TANF-app/issues/6195), [#6216](https://github.com/raft-tech/TANF-app/issues/6216))
- The spreadsheet formula-injection fix and the Celery exporter alert fix moved from In Progress to Raft (Dev) Review. ([#6222](https://github.com/raft-tech/TANF-app/issues/6222), [#6244](https://github.com/raft-tech/TANF-app/issues/6244))
- Two items stayed blocked: the Keycloak container registry robot account setup and the ACF-204 UX research plan. ([#5980](https://github.com/raft-tech/TANF-app/issues/5980), [#6056](https://github.com/raft-tech/TANF-app/issues/6056))
- 26 open items moved on to the next sprint, including the parsing service refactor, FTANF replacement research, the Go parser parity checks, and the Okta migration. ([#5567](https://github.com/raft-tech/TANF-app/issues/5567), [#5683](https://github.com/raft-tech/TANF-app/issues/5683), [#6156](https://github.com/raft-tech/TANF-app/issues/6156), [#6218](https://github.com/raft-tech/TANF-app/issues/6218))

---

⚪️ **Total Issues:** 33  
✅ **Closed:** 7  
➡️ **Moved:** 4  
⬛️ **Unchanged:** 20  
🛑 **Blocked:** 2  

---

## [Prioritized User Experience Enhancements](https://github.com/raft-tech/TANF-app/issues/4624)

- ⬛️ [Design Ideation: Explore Help Content and Naming for Report Pages (#5928)](https://github.com/raft-tech/TANF-app/issues/5928)  
_Remained in **In Progress**_ - _Moved on to the next sprint_  


## [Operational Backlog](https://github.com/raft-tech/TANF-app/issues/4627)

- ✅ [[Bug] Fix statistical weights fiscal-year and source-file selection (#6143)](https://github.com/raft-tech/TANF-app/issues/6143)  
_**Closed**_  

- ⬛️ [Add feedback report download-statistics table to Grafana for DIGIT team (#6181)](https://github.com/raft-tech/TANF-app/issues/6181)  
_Remained in **Raft (Dev) Review**_ - _Moved on to the next sprint_  

- ⬛️ [Update ETL `PipelineDefinition` to have a `completion_keys` for run finalization (#6183)](https://github.com/raft-tech/TANF-app/issues/6183)  
_Remained in **Raft (Dev) Review**_ - _Moved on to the next sprint_  

- ➡️ [[Bug]: Replace failing Celery exporter binary and correct noisy availability alerts (#6244)](https://github.com/raft-tech/TANF-app/issues/6244)  
_Moved from **In Progress** to **Raft (Dev) Review**_ - _Moved on to the next sprint_  


## [fTANF Replacement - Foundational Research & Concept Validation](https://github.com/raft-tech/TANF-app/issues/4628)

- ⬛️ [Conduct FTANF Replacement Research (#5683)](https://github.com/raft-tech/TANF-app/issues/5683)  
_Remained in **In Progress**_ - _Moved on to the next sprint_  

- ⬛️ [[Spike] Design output for a human readable submission file converter (#6168)](https://github.com/raft-tech/TANF-app/issues/6168)  
_Remained in **UX Review**_ - _Moved on to the next sprint_  


## [Bug Report Backlog](https://github.com/raft-tech/TANF-app/issues/4969)

- ✅ [[Bug] Redis cache reads can hang requests until Gunicorn aborts workers (#6169)](https://github.com/raft-tech/TANF-app/issues/6169)  
_**Closed**_  


## [TDP Knowledge Center](https://github.com/raft-tech/TANF-app/issues/5455)

- ✅ [Add alerting when the Knowledge Center goes down (#6234)](https://github.com/raft-tech/TANF-app/issues/6234)  
_**Closed**_  

- ⬛️ [[SPIKE] Separate Knowledge Center deploys and hosting from TDP releases (#6236)](https://github.com/raft-tech/TANF-app/issues/6236)  
_Remained in **Current Sprint Backlog**_ - _Moved on to the next sprint_  


## [(Re)Parse refactor - State machine](https://github.com/raft-tech/TANF-app/issues/5543)

- ✅ [Refine stuck-file notifications to report the latest actionable submission across fiscal years (#6142)](https://github.com/raft-tech/TANF-app/issues/6142)  
_**Closed**_  


## [(RE)Parsing refactor](https://github.com/raft-tech/TANF-app/issues/5565)

- ⬛️ [Introduce `ParsingService` and refactor Celery task to use it (#5567)](https://github.com/raft-tech/TANF-app/issues/5567)  
_Remained in **In Progress**_ - _Moved on to the next sprint_  


## [New React Admin](https://github.com/raft-tech/TANF-app/issues/5700)

- ⬛️ [7. Add Admin Console Deployment and Cloud.gov Runtime Configuration (#5846)](https://github.com/raft-tech/TANF-app/issues/5846)  
_Remained in **Raft (Dev) Review**_ - _Moved on to the next sprint_  


## [Go Parser](https://github.com/raft-tech/TANF-app/issues/5702)

- ⬛️ [Establish parity checks between Go and Python parser outputs (#6156)](https://github.com/raft-tech/TANF-app/issues/6156)  
_Remained in **In Progress**_ - _Moved on to the next sprint_  


## [Keycloak](https://github.com/raft-tech/TANF-app/issues/5703)

- ⬛️ [Execute canary rollout of Keycloak auth (0% to 100%) per environment (#5757)](https://github.com/raft-tech/TANF-app/issues/5757)  
_Remained in **In Progress**_ - _Moved on to the next sprint_  

- 🛑 [Create GHCR robot accounts and CI/CD deployments for Keycloak (#5980)](https://github.com/raft-tech/TANF-app/issues/5980)  
_Remained in **Blocked**_  

- ⬛️ [Migrate AMS authentication to Okta (#6218)](https://github.com/raft-tech/TANF-app/issues/6218)  
_Remained in **In Progress**_ - _Moved on to the next sprint_  


## [TDP API access](https://github.com/raft-tech/TANF-app/issues/5786)

- ⬛️ [Clean up Swagger documentation for API submissions (#6127)](https://github.com/raft-tech/TANF-app/issues/6127)  
_Remained in **In Progress**_ - _Moved on to the next sprint_  


## [TDP User Dashboard Homepage MVP](https://github.com/raft-tech/TANF-app/issues/5923)

- ⬛️ [View Submission and Report Status on the Home Page (#6202)](https://github.com/raft-tech/TANF-app/issues/6202)  
_Remained in **Current Sprint Backlog**_ - _Moved on to the next sprint_  


## [Create GHCR robot accounts and CI/CD deployments for Keycloak](https://github.com/raft-tech/TANF-app/issues/5980)

- ⬛️ [Update Docker migration document and SIA for public images (#6176)](https://github.com/raft-tech/TANF-app/issues/6176)  
_Remained in **QASP Review**_ - _Moved on to the next sprint_  


## [Support No-Caseload Reporting](https://github.com/raft-tech/TANF-app/issues/6000)

- ⬛️ [Research: Planning & Facilitation for no caseload reporting (#6060)](https://github.com/raft-tech/TANF-app/issues/6060)  
_Remained in **In Progress**_ - _Moved on to the next sprint_  


## [Optional Notes field for uploads](https://github.com/raft-tech/TANF-app/issues/6015)

- ✅ [Dev - Optional Notes Field for Feedback Report Uploads (#6017)](https://github.com/raft-tech/TANF-app/issues/6017)  
_**Closed**_  


## [ACF-204: UX research for STT form and narrative submission, validation, and admin audit](https://github.com/raft-tech/TANF-app/issues/6059)

- 🛑 [ACF-204: Create a minimal UX research plan (feasibility, preliminary research, approaches) (#6056)](https://github.com/raft-tech/TANF-app/issues/6056)  
_Remained in **Blocked**_  


## [Decouple SSP and program participation from the STT model](https://github.com/raft-tech/TANF-app/issues/6062)

- ✅ [Render upload and history sections from STT program participation (#5376)](https://github.com/raft-tech/TANF-app/issues/5376)  
_**Closed**_  

- ⬛️ [Configure fiscal-year submission eligibility per STT Section (#6095)](https://github.com/raft-tech/TANF-app/issues/6095)  
_Remained in **Current Sprint Backlog**_ - _Moved on to the next sprint_  

- ⬛️ [Apply the FRA submission-year cutoff in the user's local time zone (#6257)](https://github.com/raft-tech/TANF-app/issues/6257)  
_Remained in **In Progress**_ - _Moved on to the next sprint_  


## [Security Improvements](https://github.com/raft-tech/TANF-app/issues/6065)

- ➡️ [[Bug] Fix spreadsheet formula injection in `CASE_NUMBER` field (#6222)](https://github.com/raft-tech/TANF-app/issues/6222)  
_Moved from **In Progress** to **Raft (Dev) Review**_ - _Moved on to the next sprint_  


## [Convert Buildpacks to Docker](https://github.com/raft-tech/TANF-app/issues/6074)

- ⬛️ [Migrate Keycloak to Docker Hardened Images (#6089)](https://github.com/raft-tech/TANF-app/issues/6089)  
_Remained in **Raft (Dev) Review**_ - _Moved on to the next sprint_  


## [Design & Implement: Data Table](https://github.com/raft-tech/TANF-app/issues/6136)

- ✅ [Design: Data Table (#6137)](https://github.com/raft-tech/TANF-app/issues/6137)  
_**Closed**_  


## [Audit Testing](https://github.com/raft-tech/TANF-app/issues/6199)

- ➡️ [Establish canonical testing policy, update PR template, and refresh outdated testing documentation (#6195)](https://github.com/raft-tech/TANF-app/issues/6195)  
_Moved from **Raft (Dev) Review** to **Closed**_  

- ⬛️ [Task: Optimize backend pytest in-process execution speed (password hasher) (#6214)](https://github.com/raft-tech/TANF-app/issues/6214)  
_Remained in **Current Sprint Backlog**_ - _Moved on to the next sprint_  

- ➡️ [Task: Establish agent test-authoring guidance and developer testing docs (AGENTS.md, CONTEXT.md, docs/agents/testing.md, unit-tests.md) (#6216)](https://github.com/raft-tech/TANF-app/issues/6216)  
_Moved from **Raft (Dev) Review** to **Closed**_  


## [Make it easier to find pages in TDP](https://github.com/raft-tech/TANF-app/issues/6238)

- ⬛️ [Design: Revisit the TDP main navigation (#6239)](https://github.com/raft-tech/TANF-app/issues/6239)  
_Remained in **In Progress**_ - _Moved on to the next sprint_
