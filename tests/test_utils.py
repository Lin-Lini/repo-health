import json

import pytest

from app.utils import load, parse_int


def test_load_reads_json(tmp_path):
    payload_path = tmp_path / "payload.json"
    payload_path.write_text(json.dumps({"enabled": True, "limit": 3}), encoding="utf-8")

    assert load(payload_path) == {"enabled": True, "limit": 3}


def test_parse_int_is_strict_by_default():
    assert parse_int("42") == 42

    with pytest.raises(ValueError, match="cannot parse"):
        parse_int("bad")


def test_parse_int_can_use_explicit_default():
    assert parse_int("bad", default=0) == 0
