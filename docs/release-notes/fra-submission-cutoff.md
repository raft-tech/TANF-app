# Scheduled FRA submission-year cutoffs

Django administrators can schedule an FRA fiscal year to close at a local date
and time in a time zone they choose. To keep a published last day open in full,
schedule the cutoff for midnight at the start of the next day in that time zone.
At the cutoff, the FRA page displays its existing read-only guidance and TDP
rejects new uploads and replacement versions. Submission history and error
reports remain available.

## Staging testing steps

1. In Django Admin, open **Feature Flags** and edit `fra_submission_years`.
   Enable the flag and include FY2025 and FY2026 in `activeYears`. Add a
   `scheduledRemovals` entry for FY2025 a few minutes in the future. Set
   `localDateTime` and `timeZone` to the staging test cutoff.
   [Configuration example](../Technical-Documentation/tech-memos/feature-toggle-system.md#fra-submission-years)
2. Sign in as a Data Analyst with FRA access. Select FY2025 and an available
   quarter. Upload a synthetic FRA file, then submit a replacement for the
   same quarter. Verify both uploads are accepted before the cutoff.
3. Leave FRA Reports open through the cutoff. Verify that **Submit Report**
   disappears, the read-only guidance appears, and the previous submissions
   and their error reports remain accessible. Attempt an upload after the
   cutoff and confirm the API returns the fiscal-year read-only error.
4. Select FY2026 and verify it still accepts uploads. Restore the original flag
   configuration after testing.
