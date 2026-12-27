"""Tes untuk Latihan 3.3 — guardrail baru max_booking_days_ahead."""
from datetime import date, timedelta

from app.agent.guardrails import evaluate_booking_guardrail
from app.config import get_settings


def _clean_member() -> dict:
    return {"nim": "2301001", "name": "Raka", "fine_amount": 0}


def test_booking_terlalu_jauh_butuh_persetujuan():
    """Booking yang tanggalnya > max_booking_days_ahead dari hari ini harus memicu HITL."""
    settings = get_settings()
    far_date = (date.today() + timedelta(days=settings.max_booking_days_ahead + 3)).isoformat()
    need_hitl, reason = evaluate_booking_guardrail(
        _clean_member(),
        start_hour=9,
        end_hour=11,
        booking_date=far_date,
    )
    assert need_hitl is True
    assert "hari" in reason.lower()
    assert str(settings.max_booking_days_ahead) in reason


def test_booking_besok_lolos():
    """Booking untuk besok (dalam batas) dan durasi <= max_room_duration harus lolos tanpa approval."""
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    need_hitl, reason = evaluate_booking_guardrail(
        _clean_member(),
        start_hour=9,
        end_hour=11,
        booking_date=tomorrow,
    )
    assert need_hitl is False
    assert reason == ""
