"""Diagnostics work with both stored issues and fresh HTML measurements."""

from photomind_design.common import PreflightError


def test_preflight_lists_objects_and_measurements():
    issues = [
        {"code": "overflow", "id": "headline", "direction": "right", "px": "2329"},
        {"code": "overlap", "id": "price", "other": "offer", "width_px": "13", "height_px": "2.5"},
        {"code": "overlap", "id": "brand", "other": "logo"},
        {"code": "missing-asset"},
    ]
    error = PreflightError(issues)
    assert error.issues == issues
    assert "overflow #headline (right 2329 px)" in str(error)
    assert "overlap #price / #offer (13 x 2.5 px)" in str(error)
    assert "overlap #brand / #logo" in str(error)
    assert "missing-asset" in str(error)


def test_preflight_summary_is_bounded_but_preserves_every_issue():
    issues = [{"code": "overflow", "id": f"item{i}"} for i in range(512)]
    error = PreflightError(issues)
    assert "504 more in .issues" in str(error)
    assert "#item511" not in str(error)
    assert error.issues == issues
