"""Tests for centralized external resource links and redirect endpoints."""

from django.core.management import call_command

import pytest

from tdpservice.core.models import ResourceLink
from tdpservice.core.resource_links import DEFAULT_RESOURCE_LINKS


@pytest.mark.django_db
@pytest.mark.parametrize("slug,definition", list(DEFAULT_RESOURCE_LINKS.items()))
def test_resource_link_redirects_to_default_destination(client, slug, definition):
    """Unauthenticated GET requests redirect (302) with no-cache headers."""
    response = client.get(f"/help/resources/{slug}")

    assert response.status_code == 302
    assert response["Location"] == definition.url
    assert "no-store" in response["Cache-Control"]
    assert "no-cache" in response["Cache-Control"]
    assert "must-revalidate" in response["Cache-Control"]


@pytest.mark.django_db
def test_resource_link_supports_trailing_slash(client):
    """Redirect endpoint also accepts a trailing slash."""
    response = client.get("/help/resources/tanf-ssp-coding-instructions/")

    assert response.status_code == 302
    assert (
        response["Location"]
        == DEFAULT_RESOURCE_LINKS["tanf-ssp-coding-instructions"].url
    )


@pytest.mark.django_db
def test_resource_link_db_override_takes_precedence(client):
    """Updating a ResourceLink row overrides the code default immediately."""
    updated_url = "https://acf.gov/sites/default/files/documents/ofa/updated-2029.pdf"
    ResourceLink.objects.create(
        slug="tanf-ssp-coding-instructions",
        title="TANF/SSP Coding Instructions",
        url=updated_url,
        is_active=True,
    )

    response = client.get("/help/resources/tanf-ssp-coding-instructions")

    assert response.status_code == 302
    assert response["Location"] == updated_url


@pytest.mark.django_db
def test_inactive_resource_link_returns_404(client):
    """Deactivating a ResourceLink in Django Admin disables its redirect."""
    ResourceLink.objects.create(
        slug="tanf-ssp-coding-instructions",
        title="TANF/SSP Coding Instructions",
        url="https://acf.gov/example.pdf",
        is_active=False,
    )

    response = client.get("/help/resources/tanf-ssp-coding-instructions")

    assert response.status_code == 404


@pytest.mark.django_db
def test_unknown_resource_link_returns_404(client):
    """Unknown resource slugs return 404."""
    response = client.get("/help/resources/does-not-exist")

    assert response.status_code == 404


@pytest.mark.django_db
def test_sync_resource_links_command_creates_without_overwriting_existing():
    """sync_resource_links populates missing defaults and preserves overrides."""
    custom_url = "https://acf.gov/custom-override.pdf"
    ResourceLink.objects.create(
        slug="tanf-ssp-coding-instructions",
        title="Custom Title",
        url=custom_url,
        is_active=True,
    )

    call_command("sync_resource_links")

    assert ResourceLink.objects.count() == len(DEFAULT_RESOURCE_LINKS)
    assert (
        ResourceLink.objects.get(slug="tanf-ssp-coding-instructions").url
        == custom_url
    )

    call_command("sync_resource_links", overwrite=True)

    assert (
        ResourceLink.objects.get(slug="tanf-ssp-coding-instructions").url
        == DEFAULT_RESOURCE_LINKS["tanf-ssp-coding-instructions"].url
    )
