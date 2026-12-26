from outreach.bridge import _next_slot, today_payload
from outreach.config import load_settings


def test_bridge_module_exports_local_bind():
    from outreach.ui import HOST, serve

    assert HOST == "127.0.0.1"
    assert callable(serve)


def test_next_slot_is_iso_like():
    settings = load_settings()
    from datetime import datetime
    from zoneinfo import ZoneInfo

    stamp = _next_slot(datetime.now(ZoneInfo(settings.timezone)), settings)
    assert "T" in stamp
