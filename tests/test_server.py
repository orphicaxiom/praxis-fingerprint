"""
Tests for the praxis-fingerprint MCP server layer — specifically the
write-back path that updates a prospect note's frontmatter.

Uses a temp vault (no live HTTP, no real Obsidian vault required).
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
import frontmatter

# Set vault env BEFORE importing the server module
TMP_VAULT = Path(__file__).parent / "_tmp_vault"
PROSPECTS = TMP_VAULT / "Prospects"

os.environ["PRAXIS_VAULT_PATH"] = str(TMP_VAULT)
os.environ["PRAXIS_PROSPECTS_SUBDIR"] = "Prospects"


@pytest.fixture(autouse=True)
def temp_vault():
    """Build a fresh temp vault with two notes for each test, tear down after."""
    PROSPECTS.mkdir(parents=True, exist_ok=True)

    # A normal lead note
    lead_note = PROSPECTS / "Test Cart Co.md"
    lead_post = frontmatter.Post(
        "# Test Cart Co\n\nA test prospect.\n",
        name="Test Cart Co",
        category="golf-cart-rental",
        website="https://example.com",
        platform="",
        booking_platform="",
        platform_status="none",
        stage="lead",
        priority="high",
    )
    with open(lead_note, "wb") as f:
        frontmatter.dump(lead_post, f)

    # A do-not-contact note
    dnc_note = PROSPECTS / "DNC Cart Co.md"
    dnc_post = frontmatter.Post(
        "# DNC Cart Co\n\nA do-not-contact prospect.\n",
        name="DNC Cart Co",
        category="golf-cart-rental",
        stage="do-not-contact",
        priority="off-limits",
    )
    with open(dnc_note, "wb") as f:
        frontmatter.dump(dnc_post, f)

    # Force re-import so the server picks up the new vault path
    import importlib
    import praxis_fingerprint.server
    importlib.reload(praxis_fingerprint.server)

    yield

    # Cleanup. Skip macOS AppleDouble shadows (`._*.md`) that some
    # filesystems generate alongside real files but vanish before unlink.
    for f in PROSPECTS.glob("*.md"):
        if f.name.startswith("._"):
            continue
        f.unlink(missing_ok=True)
    PROSPECTS.rmdir()
    TMP_VAULT.rmdir()


def test_write_back_updates_frontmatter():
    from praxis_fingerprint.server import _write_back

    fake_result = {
        "platform": "GoDaddy Website Builder",
        "platform_confidence": 0.9,
        "booking_platform": "Checkfront",
        "booking_confidence": 0.8,
        "status": "confirmed",
        "evidence": [{"description": "test"}],
    }

    result = _write_back("Test Cart", fake_result)
    assert "wrote_to" in result
    assert result["platform"]["new"] == "GoDaddy Website Builder"
    assert result["booking_platform"]["new"] == "Checkfront"

    # Verify it actually hit disk
    note = PROSPECTS / "Test Cart Co.md"
    with open(note, encoding="utf-8") as f:
        post = frontmatter.load(f)
    assert post.metadata["platform"] == "GoDaddy Website Builder"
    assert post.metadata["booking_platform"] == "Checkfront"
    assert post.metadata["platform_status"] == "confirmed"
    assert "platform_scan" in post.metadata
    assert "## Activity Log" in post.content
    assert "fingerprint scan" in post.content


def test_write_back_refuses_do_not_contact():
    from praxis_fingerprint.server import _write_back

    fake_result = {
        "platform": "GoDaddy Website Builder",
        "platform_confidence": 0.9,
        "booking_platform": None,
        "booking_confidence": 0.0,
        "status": "confirmed",
        "evidence": [],
    }

    result = _write_back("DNC Cart Co", fake_result)
    assert "error" in result
    assert "do-not-contact" in result["error"]

    # Confirm note was NOT modified
    note = PROSPECTS / "DNC Cart Co.md"
    with open(note, encoding="utf-8") as f:
        post = frontmatter.load(f)
    assert "platform" not in post.metadata or not post.metadata.get("platform")
    assert "## Activity Log" not in post.content


def test_write_back_unknown_prospect():
    from praxis_fingerprint.server import _write_back

    result = _write_back("nonexistent-prospect-xyz", {
        "platform": "test", "platform_confidence": 1.0,
        "booking_platform": None, "booking_confidence": 0.0,
        "status": "confirmed", "evidence": [],
    })
    assert "error" in result
    assert "No prospect" in result["error"]


def test_write_back_fuzzy_match():
    """Substring match should resolve to the right note."""
    from praxis_fingerprint.server import _write_back

    fake_result = {
        "platform": "Wix",
        "platform_confidence": 1.0,
        "booking_platform": None,
        "booking_confidence": 0.0,
        "status": "confirmed",
        "evidence": [],
    }

    # "Test" should resolve to "Test Cart Co"
    result = _write_back("Test", fake_result)
    assert "wrote_to" in result
    assert "Test Cart Co" in result["wrote_to"]
