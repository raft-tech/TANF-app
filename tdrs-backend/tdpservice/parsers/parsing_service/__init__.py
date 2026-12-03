"""Parsing service package for DataFile processing and lifecycle orchestration."""

from .classes import ParseResult
from .lifecycle import set_error_report
from .service import (
    GO_PARSER_FEATURE_FLAG,
    GO_PARSER_POST_PARSE_TASK_NAME,
    GO_PARSER_QUEUE,
    GO_PARSER_TASK_NAME,
    ParsingService,
    logger,
)

__all__ = [
    "GO_PARSER_FEATURE_FLAG",
    "GO_PARSER_POST_PARSE_TASK_NAME",
    "GO_PARSER_QUEUE",
    "GO_PARSER_TASK_NAME",
    "ParseResult",
    "ParsingService",
    "logger",
    "set_error_report",
]
