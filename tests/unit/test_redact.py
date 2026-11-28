import json
import logging

from demopay.common.logging_setup import RedactingJsonFormatter
from demopay.common.redact import REDACTED, redact_text, redact_value


def test_bearer_token_is_redacted():
    out = redact_text("Authorization: Bearer tok-sim-0123456789abcdef01234567")
    assert "0123456789abcdef" not in out
    assert REDACTED in out


def test_admin_token_is_redacted():
    out = redact_text("x-admin-token: s3cr3t-value")
    assert "s3cr3t-value" not in out


def test_synthetic_token_alone_is_redacted():
    assert "abcdef" not in redact_text("user sent tok-sim-abcdef123456")


def test_sensitive_dict_keys_are_redacted_recursively():
    out = redact_value({"headers": {"Authorization": "Bearer x"}, "ok": "fine", "token": "abc"})
    assert out["headers"]["Authorization"] == REDACTED
    assert out["token"] == REDACTED
    assert out["ok"] == "fine"


def test_formatter_never_emits_token():
    fmt = RedactingJsonFormatter("test")
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "got Bearer abc.def", None, None)
    record.fields = {"authorization": "Bearer abc.def"}
    line = fmt.format(record)
    assert "abc.def" not in line
    assert json.loads(line)["service"] == "test"
