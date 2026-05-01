"""
Detection rules for praxis-fingerprint.

Each rule is a single positive signal: a string or regex pattern in the HTML,
HTTP headers, or a script src URL that strongly indicates a specific platform
or booking system.

Rules are deliberately rule-based, not LLM-based. The point of this server is
deterministic, auditable detection — when a result lands in the prospect note,
the human reviewer needs to be able to verify *why* without re-running the LLM.

Rule design principles
----------------------
- One concept per rule. "GoDaddy" gets multiple rules, each a distinct signal.
- Match real strings observed in production sites, not invented patterns.
  Every rule below was derived from manual HTML inspection of live sites
  running the platform in question.
- Conservative confidence weights. A unique signal (a brand-named meta tag) is
  weight 1.0; a shared signal (a generic CDN reference) is 0.4 or lower.
- Distinguish PLATFORM (the site builder: WordPress, Wix, GoDaddy) from
  BOOKING_PLATFORM (the reservation SaaS: Checkfront, FareHarbor). They live
  in separate dicts because a single page can have both.

The evidence-strings for each rule live in this file as comments above the
rule. That makes the file double as documentation for the fingerprinting
work itself.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Optional


# ---------------------------------------------------------------------------
# Rule type
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Rule:
    """
    A single detection rule.

    Attributes:
        pattern: The literal string or regex to look for. Matched
            case-insensitively against HTML body, header values, or script
            src attributes depending on `target`.
        target: Where to look. One of "html", "header:NAME", or "script_src".
        weight: Contribution to confidence if this rule fires. 0.0–1.0.
        description: Human-readable explanation of what this signal means.
            Surfaced in the evidence list so a person reviewing the result
            can understand WHY the platform was detected.
    """
    pattern: str
    target: str
    weight: float
    description: str

    def compile(self) -> re.Pattern[str]:
        return re.compile(self.pattern, re.IGNORECASE)


# ---------------------------------------------------------------------------
# Site-builder / CMS platforms
# ---------------------------------------------------------------------------
#
# These are the rules that detect WHO BUILT THE SITE.
# A site has exactly one of these (or "Hand-coded static HTML" if none match).

PLATFORM_RULES: dict[str, list[Rule]] = {
    # ----- GoDaddy Website Builder ---------------------------------------
    # Three independent signals.
    # The Starfield meta tag is the smoking gun; the others corroborate.
    "GoDaddy Website Builder": [
        Rule(
            pattern=r'meta[^>]+content="Starfield Technologies',
            target="html",
            weight=1.0,
            description="Starfield Technologies generator meta tag (GoDaddy parent).",
        ),
        Rule(
            pattern=r"img1\.wsimg\.com/isteam/",
            target="html",
            weight=0.7,
            description="GoDaddy Website Builder image CDN (img1.wsimg.com/isteam/).",
        ),
        Rule(
            pattern=r"website-builder-data-prod",
            target="html",
            weight=0.8,
            description="GoDaddy Website Builder JS bundle path.",
        ),
        Rule(
            pattern=r"static/widgets/UX\.\d",
            target="html",
            weight=0.6,
            description="GoDaddy Website Builder UX widget bundle.",
        ),
    ],

    # ----- WordPress (any flavor) ----------------------------------------
    # WordPress sites all leak wp-content / wp-includes paths. Elementor and
    # Slider Revolution add further weight when they appear together.
    "WordPress": [
        Rule(
            pattern=r"/wp-content/",
            target="html",
            weight=0.8,
            description="WordPress wp-content directory referenced.",
        ),
        Rule(
            pattern=r"/wp-includes/",
            target="html",
            weight=0.7,
            description="WordPress wp-includes directory referenced.",
        ),
        Rule(
            pattern=r"wp-emoji-release\.min\.js",
            target="html",
            weight=0.6,
            description="WordPress emoji release script.",
        ),
        Rule(
            pattern=r"meta[^>]+name=\"generator\"[^>]+WordPress",
            target="html",
            weight=1.0,
            description="WordPress generator meta tag.",
        ),
    ],

    # ----- WordPress + Elementor (refinement, not exclusive) -------------
    # Detected as a separate "platform" entry to capture the page-builder.
    # Fires when WordPress + Elementor are present together.
    "WordPress + Elementor": [
        Rule(
            pattern=r"/wp-content/plugins/elementor/",
            target="html",
            weight=1.0,
            description="Elementor page builder plugin path.",
        ),
        Rule(
            pattern=r"elementor-frontend",
            target="html",
            weight=0.7,
            description="Elementor frontend CSS/JS class.",
        ),
    ],

    # ----- Wix ------------------------------------------------------------
    "Wix": [
        Rule(
            pattern=r"static\.wixstatic\.com",
            target="html",
            weight=0.9,
            description="Wix static asset CDN (static.wixstatic.com).",
        ),
        Rule(
            pattern=r"_wixCIDX",
            target="html",
            weight=0.8,
            description="Wix client identifier cookie/var.",
        ),
        Rule(
            pattern=r"X-Wix-Request-Id",
            target="header:X-Wix-Request-Id",
            weight=1.0,
            description="X-Wix-Request-Id response header.",
        ),
    ],

    # ----- Squarespace ----------------------------------------------------
    "Squarespace": [
        Rule(
            pattern=r"static1\.squarespace\.com",
            target="html",
            weight=0.9,
            description="Squarespace asset CDN (static1.squarespace.com).",
        ),
        Rule(
            pattern=r"squarespace-cdn\.com",
            target="html",
            weight=0.9,
            description="Squarespace CDN reference.",
        ),
    ],

    # ----- GoHighLevel / LeadConnector -----------------------------------
    # These funnel-builder sites are conceptually a "platform" because the
    # whole page is rendered by the funnel.
    "GoHighLevel / LeadConnector funnel": [
        Rule(
            pattern=r"backend\.leadconnectorhq\.com",
            target="html",
            weight=1.0,
            description="LeadConnector backend preconnect (GoHighLevel funnel).",
        ),
        Rule(
            pattern=r"stcdn\.leadconnectorhq\.com",
            target="html",
            weight=0.9,
            description="LeadConnector static CDN.",
        ),
        Rule(
            pattern=r"highlevel\.com",
            target="html",
            weight=0.5,
            description="HighLevel domain reference.",
        ),
    ],

    # ----- Lovable.dev ---------------------------------------------------
    # Vibe-coded React+Vite output; characteristic asset path.
    # Identified by the lovable-uploads asset path or generator meta tag.
    "Lovable.dev": [
        Rule(
            pattern=r"lovable-uploads",
            target="html",
            weight=1.0,
            description="Lovable.dev uploads asset path.",
        ),
        Rule(
            pattern=r"<meta[^>]+content=[\"']Lovable",
            target="html",
            weight=1.0,
            description="Lovable generator meta tag.",
        ),
    ],

    # ----- Shopify --------------------------------------------------------
    "Shopify": [
        Rule(
            pattern=r"cdn\.shopify\.com",
            target="html",
            weight=1.0,
            description="Shopify CDN (cdn.shopify.com).",
        ),
        Rule(
            pattern=r"X-Shopify",
            target="header:X-Shopify-Stage",
            weight=1.0,
            description="X-Shopify response header.",
        ),
    ],

    # ----- Webflow --------------------------------------------------------
    "Webflow": [
        Rule(
            pattern=r"assets\.website-files\.com",
            target="html",
            weight=0.8,
            description="Webflow legacy asset CDN.",
        ),
        Rule(
            pattern=r"cdn\.prod\.website-files\.com",
            target="html",
            weight=0.9,
            description="Webflow production asset CDN.",
        ),
        Rule(
            pattern=r"data-wf-page",
            target="html",
            weight=0.9,
            description="Webflow page identifier attribute.",
        ),
    ],
}


# ---------------------------------------------------------------------------
# Booking / reservation platforms
# ---------------------------------------------------------------------------
#
# These are detected SEPARATELY from the site builder. A single site can
# have both — that's the whole point of the catalog (find the doubles).

BOOKING_PLATFORM_RULES: dict[str, list[Rule]] = {
    # ----- Checkfront -----------------------------------------------------
    "Checkfront": [
        Rule(
            pattern=r"[a-z0-9-]+\.checkfront\.com",
            target="html",
            weight=1.0,
            description="Checkfront subdomain reference (tenant-specific URL).",
        ),
        Rule(
            pattern=r'host:\s*["\'][^"\']+\.checkfront\.com',
            target="html",
            weight=1.0,
            description="Checkfront widget JS config block.",
        ),
    ],

    # ----- FareHarbor -----------------------------------------------------
    "FareHarbor": [
        Rule(
            pattern=r"fareharbor\.com/embeds/",
            target="html",
            weight=1.0,
            description="FareHarbor embed script.",
        ),
        Rule(
            pattern=r"fhButtonContainer",
            target="html",
            weight=0.9,
            description="FareHarbor button container markup.",
        ),
        Rule(
            pattern=r"fareharbor\.com",
            target="html",
            weight=0.5,
            description="FareHarbor domain reference.",
        ),
    ],

    # ----- Hospitable -----------------------------------------------------
    "Hospitable": [
        Rule(
            pattern=r"hospitable\.com",
            target="html",
            weight=0.7,
            description="Hospitable domain reference.",
        ),
        Rule(
            pattern=r"book\.hospitable\.com",
            target="html",
            weight=1.0,
            description="Hospitable booking subdomain.",
        ),
    ],

    # ----- Beds24 ---------------------------------------------------------
    "Beds24": [
        Rule(
            pattern=r"beds24\.com",
            target="html",
            weight=1.0,
            description="Beds24 domain reference.",
        ),
    ],

    # ----- BookingKoala ---------------------------------------------------
    "BookingKoala": [
        Rule(
            pattern=r"bookingkoala\.com",
            target="html",
            weight=1.0,
            description="BookingKoala domain reference.",
        ),
    ],

    # ----- Areservation (legacy hotel PMS) -------------------------------
    # Legacy hotel/PMS reservation platform; appears on hand-coded sites
    # whose bookings are managed by an external property's PMS.
    "areservation.com": [
        Rule(
            pattern=r"link\.areservation\.com",
            target="html",
            weight=1.0,
            description="areservation.com booking link (hotel PMS).",
        ),
    ],
}


# ---------------------------------------------------------------------------
# The "no platform" / hand-coded case
# ---------------------------------------------------------------------------
#
# Detection by ABSENCE: if no PLATFORM_RULES match AND the page references
# only local relative stylesheets, it's hand-coded static HTML. This case
# is handled in the engine, not here, because it's defined by what's
# missing rather than what's present.


def all_platforms() -> list[str]:
    """All known site-builder platform names."""
    return list(PLATFORM_RULES.keys())


def all_booking_platforms() -> list[str]:
    """All known booking platform names."""
    return list(BOOKING_PLATFORM_RULES.keys())
