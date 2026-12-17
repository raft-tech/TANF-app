"""Central registry and resolver for external resource document redirects."""

from dataclasses import dataclass


@dataclass(frozen=True)
class ResourceLinkDefinition:
    """Default metadata and destination URL for a centralized resource link."""

    slug: str
    title: str
    url: str
    description: str


DEFAULT_RESOURCE_LINKS: dict[str, ResourceLinkDefinition] = {
    "tanf-ssp-coding-instructions": ResourceLinkDefinition(
        slug="tanf-ssp-coding-instructions",
        title="TANF and SSP-MOE (ACF-199 / ACF-209) Coding Instructions",
        url=(
            "https://acf.gov/sites/default/files/documents/ofa/"
            "acf-199209-TANFSSP-data-report-instructions-valid-thru-2028-12.pdf"
        ),
        description=(
            "Instructions and definitions for completion of forms ACF-199 "
            "(TANF Data Report) and ACF-209 (SSP-MOE Data Report)."
        ),
    ),
    "tribal-tanf-coding-instructions": ResourceLinkDefinition(
        slug="tribal-tanf-coding-instructions",
        title="Tribal TANF Data Coding Instructions",
        url=(
            "https://acf.gov/sites/default/files/documents/ofa/"
            "tribal-tanf-data-report-instructions-valid-thru-2028-09.pdf"
        ),
        description=(
            "File coding instructions addressing each data point that Tribal "
            "TANF grantees are required to report upon."
        ),
    ),
    "transmission-file-layouts-and-edits": ResourceLinkDefinition(
        slug="transmission-file-layouts-and-edits",
        title="Transmission File Layouts & Edits",
        url=(
            "https://www.acf.hhs.gov/ofa/policy-guidance/"
            "final-tanf-ssp-moe-data-reporting-system-transmission-files-layouts-and-edits"
        ),
        description=(
            "All transmission file layouts and edits (i.e. error codes) for "
            "TANF and SSP-MOE data reporting."
        ),
    ),
    "transmission-file-header-trailer-layout": ResourceLinkDefinition(
        slug="transmission-file-header-trailer-layout",
        title="Transmission File Header and Trailer Record Layout",
        url=(
            "https://acf.gov/sites/default/files/documents/ofa/"
            "transmission_file_header_trailer_record.pdf"
        ),
        description=(
            "Record layout and definitions for transmission file header and "
            "trailer records."
        ),
    ),
    "fra-work-outcomes-instructions": ResourceLinkDefinition(
        slug="fra-work-outcomes-instructions",
        title="Work Outcomes of TANF Exiters Report Instructions",
        url=(
            "https://acf.gov/sites/default/files/documents/ofa/"
            "1A.Instructions-work-outcomes-of-TANF-exiters-report.pdf"
        ),
        description=(
            "Instructions for the FRA Work Outcomes of TANF Exiters report."
        ),
    ),
    "fra-work-outcomes-example-submission": ResourceLinkDefinition(
        slug="fra-work-outcomes-example-submission",
        title="Work Outcomes of TANF Exiters Example File Submission",
        url=(
            "https://acf.gov/sites/default/files/documents/ofa/"
            "1B.TANF-work-outcomes-of-TANF-exiters-report-example-file-submission.zip"
        ),
        description=(
            "Example file submission and technical resource guide for the "
            "FRA Work Outcomes of TANF Exiters report."
        ),
    ),
}


def resolve_resource_link_url(slug: str) -> str | None:
    """Resolve the destination URL for a resource slug.

    Checks the ``ResourceLink`` database table first so admins can override
    destinations without redeploying, then falls back to ``DEFAULT_RESOURCE_LINKS``.
    """
    from tdpservice.core.models import ResourceLink

    override = ResourceLink.objects.filter(slug=slug).first()
    if override is not None:
        return override.url if override.is_active else None

    default = DEFAULT_RESOURCE_LINKS.get(slug)
    return default.url if default is not None else None
