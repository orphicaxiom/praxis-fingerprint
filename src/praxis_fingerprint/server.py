"""
praxis-fingerprint: MCP server for detecting site-builder and booking
platforms used by a target URL.

Two tools exposed:
    fingerprint(url, write_back_to=None) -> result
    fingerprint_batch(urls, delay_seconds=1.0) -> [result, ...]

Both tools are READ-ONLY by default. Optional write-back to an Obsidian
vault note is supported when `write_back_to` is explicitly set to the
slug of a target note.

Polite-citizen defaults:
    - User-Agent identifies the scanner: "praxis-fingerprint/0.1 (+localpraxis.com)"
    - Batch fetches sleep `delay_seconds` between requests (default 1.0s)
    - 10-second timeout per request, single retry on transient errors
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

import frontmatter
from mcp.server.fastmcp import FastMCP

from praxis_fingerprint.engine import (
    DEFAULT_TIMEOUT,
    DEFAULT_USER_AGENT,
    fetch_and_detect,
)

# ---------------------------------------------------------------------------
# Configuration (write-back is opt-in and reads PRAXIS_VAULT_PATH from env)
# ---------------------------------------------------------------------------

VAULT_PATH = Path(os.environ.get("PRAXIS_VAULT_PATH", "")).expanduser()
PROSPECTS_SUBDIR = os.environ.get("PRAXIS_PROSPECTS_SUBDIR", "Prospects")
PROSPECTS_DIR = VAULT_PATH / PROSPECTS_SUBDIR if VAULT_PATH else None

mcp = FastMCP("praxis-fingerprint")


# ---------------------------------------------------------------------------
# Vault write helper (only used when write_back_to is set)
# ---------------------------------------------------------------------------


def _resolve_note(slug_or_name: str) -> Optional[Path]:
    """Find a prospect note by filename or fuzzy match on stem."""
    if not PROSPECTS_DIR or not PROSPECTS_DIR.exists():
        return None

    for ext in ("", ".md"):
        candidate = PROSPECTS_DIR / f"{slug_or_name}{ext}"
        if candidate.exists() and candidate.suffix == ".md":
            return candidate

    # rglob so we match notes nested under category subdirectories.
    # Skip workspace meta dirs (_recon, _templates, etc.) and OS artifacts
    # (macOS AppleDouble `._foo.md`). The skip check is scoped to path
    # components BELOW the vault root — directory names above the vault
    # are not the user's concern.
    needle = slug_or_name.lower()
    for note in PROSPECTS_DIR.rglob("*.md"):
        if note.name.startswith(("_", ".")):
            continue
        rel_parts = note.relative_to(PROSPECTS_DIR).parts
        if any(part.startswith(("_", ".")) and part != note.name for part in rel_parts):
            continue
        if needle in note.stem.lower():
            return note

    return None


def _write_back(slug_or_name: str, result_dict: dict[str, Any]) -> dict[str, Any]:
    """
    Update a prospect note's frontmatter with the fingerprint result.
    Updates platform, booking_platform, platform_status, platform_scan.
    Appends a timestamped activity log entry citing the evidence count.
    """
    if not PROSPECTS_DIR:
        return {"error": "PRAXIS_VAULT_PATH not set; cannot write back."}

    path = _resolve_note(slug_or_name)
    if not path:
        return {"error": f"No prospect note found matching '{slug_or_name}'."}

    with open(path, encoding="utf-8") as f:
        post = frontmatter.load(f)

    # Refuse to write to do-not-contact notes — safety rail enforced for vault writes
    if (post.metadata.get("stage") or "").lower() == "do-not-contact":
        return {
            "error": (
                f"'{path.stem}' is do-not-contact and will not be modified. "
                f"Edit in Obsidian if intentional."
            )
        }

    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    old_platform = post.metadata.get("platform")
    old_booking = post.metadata.get("booking_platform")

    post.metadata["platform"] = result_dict.get("platform") or ""
    post.metadata["booking_platform"] = result_dict.get("booking_platform") or ""
    post.metadata["platform_status"] = result_dict.get("status")
    post.metadata["platform_scan"] = today

    log_line = (
        f"- {today} — fingerprint scan: "
        f"platform={result_dict.get('platform') or 'none'} "
        f"({result_dict.get('platform_confidence')} conf), "
        f"booking={result_dict.get('booking_platform') or 'none'} "
        f"({result_dict.get('booking_confidence')} conf), "
        f"{len(result_dict.get('evidence', []))} signals"
    )

    if "## Activity Log" in post.content:
        post.content = post.content.rstrip() + f"\n{log_line}\n"
    else:
        post.content = post.content.rstrip() + f"\n\n## Activity Log\n\n{log_line}\n"

    with open(path, "wb") as f:
        frontmatter.dump(post, f)

    return {
        "wrote_to": str(path.relative_to(VAULT_PATH)),
        "platform": {"old": old_platform, "new": result_dict.get("platform")},
        "booking_platform": {"old": old_booking, "new": result_dict.get("booking_platform")},
    }


# ---------------------------------------------------------------------------
# MCP tools
# ---------------------------------------------------------------------------


@mcp.tool()
def fingerprint(
    url: str,
    write_back_to: Optional[str] = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """
    Fetch a URL and detect its site-builder platform and booking system.

    Returns a structured result with detected platform(s), confidence scores,
    detection status, and the specific evidence (HTML strings, headers) that
    triggered each detection.

    READ-ONLY by default. To update a prospect note's frontmatter with the
    result, pass `write_back_to=<prospect_slug>`. The note's platform,
    booking_platform, platform_status, and platform_scan fields are updated
    in place, and an activity log entry is appended.

    Refuses to write back to notes marked stage='do-not-contact'.

    Args:
        url: The URL to fingerprint. Schema is added if missing.
        write_back_to: Optional prospect slug or name substring to update.
        timeout: HTTP timeout in seconds (default 10).

    Returns:
        FingerprintResult dict, plus a 'write_back' field if write_back_to was set.
    """
    result = fetch_and_detect(url, timeout=timeout)
    out = result.to_dict()

    if write_back_to:
        out["write_back"] = _write_back(write_back_to, out)

    return out


@mcp.tool()
def fingerprint_batch(
    urls: list[str],
    delay_seconds: float = 1.0,
    write_back_to: Optional[list[str]] = None,
    timeout: float = DEFAULT_TIMEOUT,
) -> dict[str, Any]:
    """
    Fingerprint a list of URLs in sequence, with a polite delay between
    requests. Optionally write each result back to a corresponding prospect.

    The `write_back_to` list, if provided, must be the same length as `urls`.
    Each element is the slug to update with that URL's result, or None to
    skip write-back for that URL.

    Args:
        urls: URLs to fingerprint, in order.
        delay_seconds: Pause between requests (default 1.0s, polite default).
        write_back_to: Optional list of prospect slugs (same length as urls).
        timeout: HTTP timeout per request in seconds.

    Returns:
        {"count": int, "results": [FingerprintResult, ...]}
    """
    if write_back_to is not None and len(write_back_to) != len(urls):
        return {
            "error": (
                f"write_back_to length ({len(write_back_to)}) must match "
                f"urls length ({len(urls)})."
            )
        }

    results = []
    for i, url in enumerate(urls):
        if i > 0 and delay_seconds > 0:
            time.sleep(delay_seconds)

        result = fetch_and_detect(url, timeout=timeout)
        out = result.to_dict()

        if write_back_to and write_back_to[i]:
            out["write_back"] = _write_back(write_back_to[i], out)

        results.append(out)

    return {"count": len(results), "results": results}


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def main() -> None:
    mcp.run()


if __name__ == "__main__":
    main()
