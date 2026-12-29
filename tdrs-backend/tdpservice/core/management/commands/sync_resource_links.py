"""Sync default resource links into the ResourceLink database table."""

from django.core.management.base import BaseCommand

from tdpservice.core.models import ResourceLink
from tdpservice.core.resource_links import DEFAULT_RESOURCE_LINKS


class Command(BaseCommand):
    """Create or optionally update ResourceLink rows from DEFAULT_RESOURCE_LINKS."""

    help = "Sync default external resource links into the ResourceLink table."

    def add_arguments(self, parser):
        """Define optional CLI flags."""
        parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Overwrite existing ResourceLink URLs and metadata with code defaults.",
        )

    def handle(self, *args, **options):
        """Sync default resource links."""
        overwrite = options["overwrite"]
        created_count = 0
        updated_count = 0

        for slug, definition in DEFAULT_RESOURCE_LINKS.items():
            defaults = {
                "title": definition.title,
                "url": definition.url,
                "description": definition.description,
                "is_active": True,
            }
            if overwrite:
                _, created = ResourceLink.objects.update_or_create(
                    slug=slug, defaults=defaults
                )
                if created:
                    created_count += 1
                else:
                    updated_count += 1
            else:
                _, created = ResourceLink.objects.get_or_create(
                    slug=slug, defaults=defaults
                )
                if created:
                    created_count += 1

        self.stdout.write(
            self.style.SUCCESS(
                f"Synced resource links: {created_count} created, {updated_count} updated."
            )
        )
