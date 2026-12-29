"""Integration tests for large TANF datafile parsing."""

import os

from django.core.files.storage import InMemoryStorage
from django.core.files.uploadedfile import SimpleUploadedFile

import pytest

from tdpservice.data_files.models import DataFile, Section
from tdpservice.data_files.test.factories import DataFileFactory
from tdpservice.parsers import aggregates, util
from tdpservice.parsers.models import (
    DataFileSummary,
    ParserError,
    ParserErrorCategoryChoices,
)
from tdpservice.parsers.test.factories import DataFileSummaryFactory
from tdpservice.parsers.test.helpers import parse_datafile
from tdpservice.search_indexes.models.tanf import TANF_T1, TANF_T2, TANF_T3
from tdpservice.stts.models import STT, Region
from tdpservice.users.test.factories import STTUserFactory


class TestParseLargeFiles:
    """Tests for large and long-running parse scenarios."""

    @pytest.fixture(scope="class")
    def parsed_big_file(self, django_db_setup, django_db_blocker):
        """Return parsed big_file and its DataFileSummary once per class."""
        file_field = DataFile._meta.get_field("file")
        orig_storage = file_field.storage
        file_field.storage = InMemoryStorage()
        try:
            with django_db_blocker.unblock():
                region, _ = Region.objects.get_or_create(id=5)
                stt, _ = STT.objects.get_or_create(
                    name="Wisconsin", region=region, stt_code="55"
                )
                stt_user = STTUserFactory.create()
                big_file = util.create_test_datafile("ADS.E2J.FTP1.TS06", stt_user, stt)
                big_file.year = 2022
                big_file.quarter = "Q1"
                big_file.save()
                dfs = DataFileSummaryFactory.create(datafile=big_file)
                parse_datafile(dfs, big_file)
                yield big_file, dfs
                dfs.delete()
                big_file.delete()
                stt_user.delete()
        finally:
            file_field.storage = orig_storage

    @pytest.mark.django_db
    def test_big_file_status_and_case_aggregates(self, parsed_big_file):
        """Test status and case aggregates for ADS.E2J.FTP1.TS06."""
        _datafile, dfs = parsed_big_file
        dfs.status = dfs.get_status()
        assert dfs.status == DataFileSummary.Status.ACCEPTED_WITH_ERRORS

        dfs.case_aggregates = aggregates.case_aggregates_by_month(
            dfs.datafile, dfs.status
        )
        assert dfs.case_aggregates == {
            "months": [
                {
                    "month": "Oct",
                    "accepted_without_errors": 11,
                    "accepted_with_errors": 259,
                },
                {
                    "month": "Nov",
                    "accepted_without_errors": 12,
                    "accepted_with_errors": 261,
                },
                {
                    "month": "Dec",
                    "accepted_without_errors": 15,
                    "accepted_with_errors": 257,
                },
            ],
            "rejected": 0,
        }

    @pytest.mark.django_db
    def test_big_file_record_counts(self, parsed_big_file):
        """Test record counts for ADS.E2J.FTP1.TS06."""
        _datafile, _dfs = parsed_big_file
        assert TANF_T1.objects.count() == 815
        assert TANF_T2.objects.count() == 882
        assert TANF_T3.objects.count() == 1376

    @pytest.mark.django_db
    @pytest.mark.skip(reason="long runtime")
    def test_parse_super_big_s1_file(self, super_big_s1_file, dfs):
        """Test parsing super_big_s1_file and validate all records are created."""
        super_big_s1_file.year = 2023
        super_big_s1_file.quarter = "Q2"
        super_big_s1_file.save()

        dfs.datafile = super_big_s1_file
        dfs.save()

        parse_datafile(dfs, super_big_s1_file)
        expected_t1_record_count = 96497
        expected_t2_record_count = 112622
        expected_t3_record_count = 172552

        assert TANF_T1.objects.count() == expected_t1_record_count
        assert TANF_T2.objects.count() == expected_t2_record_count
        assert TANF_T3.objects.count() == expected_t3_record_count

    @pytest.mark.django_db
    def test_parse_big_s1_file_with_rollback(self, settings, stt_user, stt, dfs):
        """Test multi-batch rollback on error using a small fixture and small batch size."""
        settings.BULK_CREATE_BATCH_SIZE = 2
        sample_path = os.path.join(
            os.path.dirname(__file__), "data", "small_tanf_section1.txt"
        )
        with open(sample_path, "r") as f:
            lines = f.read().splitlines()
        # Replace trailing TRAILER with a duplicate HEADER to trigger PRE_CHECK rollback
        # after multiple batches of size 2 have been flushed.
        rollback_content = "\n".join(lines[:-1] + [lines[0]]) + "\n"

        section = Section.objects.get(program__code="TAN", name="Active Case Data")
        rollback_file = DataFileFactory.create(
            user=stt_user,
            stt=stt,
            section=section,
            year=2021,
            quarter="Q1",
            file=SimpleUploadedFile(
                "small_tanf_rollback.txt", rollback_content.encode("utf-8")
            ),
        )

        dfs.datafile = rollback_file
        dfs.save()

        parse_datafile(dfs, rollback_file)

        parser_errors = ParserError.objects.filter(file=rollback_file)
        assert parser_errors.count() == 1

        err = parser_errors.first()

        assert err.row_number == len(lines)
        assert err.error_type == ParserErrorCategoryChoices.PRE_CHECK
        assert err.error_message == "Multiple headers found."
        assert err.content_type is None
        assert err.object_id is None

        assert TANF_T1.objects.filter(datafile=rollback_file).count() == 0
        assert TANF_T2.objects.filter(datafile=rollback_file).count() == 0
        assert TANF_T3.objects.filter(datafile=rollback_file).count() == 0
