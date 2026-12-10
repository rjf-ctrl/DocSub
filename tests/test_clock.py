from app.clock import CLINIC_TZ, local_today, utc_now


def test_clock_helpers():
    assert utc_now().tzinfo is not None
    assert CLINIC_TZ.key == "Asia/Kolkata"
    assert local_today() is not None
