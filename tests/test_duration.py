from __future__ import annotations

import pytest

from lehnsherr.duration import format_hms, parse_hms


def test_parse_and_format():
    assert parse_hms("01:30:00") == 5400
    assert parse_hms("90:00") == 5400
    assert format_hms(187804) == "52:10:04"
    for bad in ("1h", "01:90:00", "00:00"):
        with pytest.raises(ValueError):
            parse_hms(bad)
