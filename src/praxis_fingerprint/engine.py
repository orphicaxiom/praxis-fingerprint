"""
Detection engine for praxis-fingerprint.

Pure functions only. The MCP layer in server.py wraps these. Keeping the
engine MCP-free means it's directly testable and reusable from any other
context (CLI, batch script, future agent, whatever).

Two main entry points:
    - detect(html, headers) -> FingerprintResult  (offline, no I/O)
    - fetch_and_detect(url, ...) -> FingerprintResult  (does the HTTP)
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Optional

import httpx

from praxis_fingerprint.rules import (
    BOOKING_PLATFORM_RULES,
    PLATFORM_RULES,
    Rule,
)

# ---------------------------------------------------------------------------
# Result types
# ---------------------------------------------------------------------------


@dataclass
class EvidenceItem:
    """A single rule that fired during detection."""
    platform: str
    pattern: str
    description: str
    weight: float
    matched_text: str   # the actual substring that matched, truncated

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class FingerprintResult:
    """The full detection result for one URL."""
    url: str
    platform: Optional[str]
    platform_confidence: float
    booking_platform: Optional[str]
    booking_confidence: float
    status: str   # "confirmed" | "low-confidence" | "none" | "fetch-failed" | "dns-failed"
    evidence: list[EvidenceItem] = field(default_factory=list)
    error: Optional[str] = None
    http_status: Optional[int] = None

    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        d["evidence"] = [e.to_dict() if isinstance(e, EvidenceItem) else e
                         for e in self.evidence]
        return d


# ---------------------------------------------------------------------------
# Pure detection (no I/O)
# ---------------------------------------------------------------------------


# Confidence threshold below which we mark a result "low-confidence" rather
# than "confirmed". Tuned conservatively — single-signal matches with weight
# below this threshold are surfaced but flagged.
CONFIRMED_THRESHOLD = 0.7


def _check_rule(rule: Rule, html: str, headers: dict[str, str]) -> Optional[str]:
    """
    Check one rule. Returns the matched substring if it fires, else None.
    """
    pattern = rule.compile()

    if rule.target == "html":
        m = pattern.search(html)
        if m:
            # Trim to ~80 chars around the match for readable evidence
            start = max(0, m.start() - 20)
            end = min(len(html), m.end() + 20)
            return html[start:end].strip()
        return None

    if rule.target.startswith("header:"):
        header_name = rule.target.split(":", 1)[1]
        # httpx normalizes header names to lowercase; check both
        for key in (header_name, header_name.lower()):
            if key in headers:
                value = headers[key]
                if pattern.search(key) or pattern.search(value):
                    return f"{key}: {value}"
        return None

    if rule.target == "script_src":
        # Find all <script src="..."> attributes and check pattern
        for src_match in re.finditer(r'<script[^>]+src=["\']([^"\']+)["\']', html, re.IGNORECASE):
            src = src_match.group(1)
            if pattern.search(src):
                return src
        return None

    return None


def _evaluate_ruleset(
    ruleset: dict[str, list[Rule]],
    html: str,
    headers: dict[str, str],
) -> tuple[Optional[str], float, list[EvidenceItem]]:
    """
    Run every rule for every platform in a ruleset. Return the best-scoring
    platform, its accumulated confidence (capped at 1.0), and the evidence.

    A platform's score is the sum of weights of its firing rules, capped at
    1.0. The "winning" platform is the one with the highest score, with ties
    broken by alphabetical order for determinism.
    """
    scores: dict[str, float] = {}
    evidence_by_platform: dict[str, list[EvidenceItem]] = {}

    for platform, rules in ruleset.items():
        for rule in rules:
            matched = _check_rule(rule, html, headers)
            if matched:
                scores[platform] = min(1.0, scores.get(platform, 0.0) + rule.weight)
                evidence_by_platform.setdefault(platform, []).append(
                    EvidenceItem(
                        platform=platform,
                        pattern=rule.pattern,
                        description=rule.description,
                        weight=rule.weight,
                        matched_text=matched[:120],
                    )
                )

    if not scores:
        return None, 0.0, []

    # Pick highest score, deterministic tiebreak
    best = max(scores.items(), key=lambda x: (x[1], -ord(x[0][0])))
    return best[0], best[1], evidence_by_platform[best[0]]


def detect(url: str, html: str, headers: Optional[dict[str, str]] = None) -> FingerprintResult:
    """
    Run all detection rules against an HTML body and headers.

    Pure function — no I/O. Useful for testing with fixture HTML.

    Args:
        url: The URL the HTML came from (for the result, not for fetching).
        html: The full response body as text.
        headers: Response headers as a flat dict.
    """
    headers = headers or {}

    platform, platform_conf, platform_evidence = _evaluate_ruleset(
        PLATFORM_RULES, html, headers
    )
    booking, booking_conf, booking_evidence = _evaluate_ruleset(
        BOOKING_PLATFORM_RULES, html, headers
    )

    # Hand-coded detection: no platform matched but body looks like a real
    # HTML page with local-only stylesheets. Conservative — only fires when
    # both conditions clearly hold.
    if platform is None and html and len(html) > 500:
        has_local_css = bool(re.search(r'<link[^>]+href=["\'](?!https?://)[^"\']+\.css', html, re.IGNORECASE))
        has_no_external_cdn = not re.search(
            r'(cdn\.|googleapis\.com|cloudflare\.com|bootstrapcdn|jsdelivr)',
            html, re.IGNORECASE
        )
        if has_local_css and has_no_external_cdn:
            platform = "Hand-coded static HTML"
            platform_conf = 0.8
            platform_evidence = [EvidenceItem(
                platform="Hand-coded static HTML",
                pattern="absence-of-cms-signals",
                description="No CMS fingerprints detected; only local relative stylesheets present.",
                weight=0.8,
                matched_text="(detection-by-absence)",
            )]

    if platform_conf >= CONFIRMED_THRESHOLD:
        status = "confirmed"
    elif platform is not None:
        status = "low-confidence"
    else:
        status = "none"

    return FingerprintResult(
        url=url,
        platform=platform,
        platform_confidence=round(platform_conf, 2),
        booking_platform=booking,
        booking_confidence=round(booking_conf, 2),
        status=status,
        evidence=platform_evidence + booking_evidence,
    )


# ---------------------------------------------------------------------------
# Fetch-and-detect (does the I/O)
# ---------------------------------------------------------------------------


DEFAULT_USER_AGENT = "praxis-fingerprint/0.1 (+https://localpraxis.com)"
DEFAULT_TIMEOUT = 10.0


def fetch_and_detect(
    url: str,
    *,
    timeout: float = DEFAULT_TIMEOUT,
    user_agent: str = DEFAULT_USER_AGENT,
    follow_redirects: bool = True,
) -> FingerprintResult:
    """
    Fetch a URL and run detection. Handles DNS failures, timeouts, and
    non-2xx responses gracefully — they show up in the result, not as
    exceptions.
    """
    if not url.startswith(("http://", "https://")):
        url = f"https://{url}"

    try:
        with httpx.Client(
            timeout=timeout,
            follow_redirects=follow_redirects,
            headers={"User-Agent": user_agent},
        ) as client:
            response = client.get(url)
    except httpx.ConnectError as e:
        msg = str(e).lower()
        if "name or service not known" in msg or "nodename nor servname" in msg or "name resolution" in msg:
            status = "dns-failed"
        else:
            status = "fetch-failed"
        return FingerprintResult(
            url=url, platform=None, platform_confidence=0.0,
            booking_platform=None, booking_confidence=0.0,
            status=status, error=str(e),
        )
    except httpx.HTTPError as e:
        return FingerprintResult(
            url=url, platform=None, platform_confidence=0.0,
            booking_platform=None, booking_confidence=0.0,
            status="fetch-failed", error=str(e),
        )

    if response.status_code >= 400:
        return FingerprintResult(
            url=url, platform=None, platform_confidence=0.0,
            booking_platform=None, booking_confidence=0.0,
            status="fetch-failed",
            error=f"HTTP {response.status_code}",
            http_status=response.status_code,
        )

    headers = dict(response.headers)
    result = detect(str(response.url), response.text, headers)
    result.http_status = response.status_code
    return result
