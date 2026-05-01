"""
Tests for praxis-fingerprint detection engine.

Uses synthetic fixture HTML representing each supported platform
combination. No live HTTP — these tests must pass in any environment.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from praxis_fingerprint.engine import detect

FIXTURES = Path(__file__).parent / "fixtures"


def _load(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# GoDaddy detection
# ---------------------------------------------------------------------------


def test_godaddy_detected():
    html = _load("godaddy_builder.html")
    result = detect("https://example.com", html)
    assert result.platform == "GoDaddy Website Builder"
    assert result.platform_confidence >= 0.7
    assert result.status == "confirmed"


def test_godaddy_evidence_includes_starfield_tag():
    html = _load("godaddy_builder.html")
    result = detect("https://example.com", html)
    descriptions = [e.description for e in result.evidence]
    assert any("Starfield" in d for d in descriptions)


def test_godaddy_no_booking_platform():
    html = _load("godaddy_builder.html")
    result = detect("https://example.com", html)
    assert result.booking_platform is None


# ---------------------------------------------------------------------------
# GoHighLevel + Checkfront (the double-stack case — the whole point)
# ---------------------------------------------------------------------------


def test_highlevel_detected_as_platform():
    html = _load("highlevel_checkfront.html")
    result = detect("https://example.com", html)
    assert result.platform == "GoHighLevel / LeadConnector funnel"
    assert result.platform_confidence >= 0.7


def test_checkfront_detected_as_booking_platform():
    html = _load("highlevel_checkfront.html")
    result = detect("https://example.com", html)
    assert result.booking_platform == "Checkfront"
    assert result.booking_confidence >= 0.7


def test_double_stacked_returns_both():
    """The whole point of separating platform from booking_platform."""
    html = _load("highlevel_checkfront.html")
    result = detect("https://example.com", html)
    assert result.platform is not None
    assert result.booking_platform is not None
    assert result.platform != result.booking_platform


# ---------------------------------------------------------------------------
# Hand-coded static HTML (detection by absence)
# ---------------------------------------------------------------------------


def test_handcoded_detected_by_absence():
    html = _load("handcoded_static.html")
    result = detect("https://example.com", html)
    assert result.platform == "Hand-coded static HTML"


def test_handcoded_areservation_booking():
    html = _load("handcoded_static.html")
    result = detect("https://example.com", html)
    assert result.booking_platform == "areservation.com"


# ---------------------------------------------------------------------------
# Wix
# ---------------------------------------------------------------------------


def test_wix_detected():
    html = _load("wix_storefront.html")
    result = detect("https://example.com", html)
    assert result.platform == "Wix"
    assert result.status == "confirmed"


# ---------------------------------------------------------------------------
# WordPress + Elementor + FareHarbor (the WP+page-builder+booking case)
# ---------------------------------------------------------------------------


def test_wp_elementor_detected():
    html = _load("wp_elementor_fareharbor.html")
    result = detect("https://example.com", html)
    # Either WordPress or WordPress+Elementor is acceptable; Elementor wins
    # on weight if its rules fire, which they should here
    assert result.platform in ("WordPress + Elementor", "WordPress")


def test_fareharbor_detected_with_wp():
    html = _load("wp_elementor_fareharbor.html")
    result = detect("https://example.com", html)
    assert result.booking_platform == "FareHarbor"


# ---------------------------------------------------------------------------
# Empty / garbage input
# ---------------------------------------------------------------------------


def test_empty_html_returns_none():
    result = detect("https://example.com", "")
    assert result.platform is None
    assert result.booking_platform is None
    assert result.status == "none"


def test_unknown_html_returns_none():
    """A page with no known fingerprints should not return a phantom platform."""
    html = "<!DOCTYPE html><html><body><h1>Just text.</h1></body></html>"
    result = detect("https://example.com", html)
    assert result.platform is None
    assert result.booking_platform is None


# ---------------------------------------------------------------------------
# Result shape (the contract MCP clients depend on)
# ---------------------------------------------------------------------------


def test_result_to_dict_shape():
    html = _load("highlevel_checkfront.html")
    result = detect("https://example.com", html)
    d = result.to_dict()

    for key in (
        "url", "platform", "platform_confidence",
        "booking_platform", "booking_confidence",
        "status", "evidence",
    ):
        assert key in d, f"Missing key: {key}"

    assert isinstance(d["evidence"], list)
    if d["evidence"]:
        for key in ("platform", "pattern", "description", "weight", "matched_text"):
            assert key in d["evidence"][0], f"Evidence missing key: {key}"


def test_evidence_includes_matched_text():
    """Evidence should show the actual string that matched, not just the rule."""
    html = _load("godaddy_builder.html")
    result = detect("https://example.com", html)
    assert result.evidence
    for item in result.evidence:
        assert item.matched_text
        assert len(item.matched_text) <= 120
