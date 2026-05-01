# praxis-fingerprint

An MCP server that fingerprints which site-builder and booking platform a website is using. Takes a URL, returns structured detection results with confidence scores and the specific HTML/header signals that triggered each match.

Built for [Local Praxis](https://localpraxis.com), a custom-software practice for small businesses. Designed to identify operators paying for overlapping SaaS — a CRM-funnel layered on top of a booking widget, two subscriptions doing one job — so they can be replaced with owned tooling.

## Why this exists

Generic stack detectors (Wappalyzer and friends) collapse "what is this site running" into a single answer. The pattern this server is built to surface is different: a site can have a **site-builder platform** (WordPress, Wix, GoDaddy) AND a **booking platform** (Checkfront, FareHarbor, Hospitable) at the same time, and the two are fully independent. Detecting them separately, with explicit weighted evidence per signal, is the whole point.

Detection is fully deterministic: a rule library of literal strings and regexes, weighted, with no LLM in the loop. Every result is auditable — the evidence list shows the exact substring that triggered each match.

## Tools

| Tool | What it does |
|---|---|
| `fingerprint(url, write_back_to=None)` | Fetch a URL, run detection, return platform + booking platform + evidence. Optionally update a target note's frontmatter in place. |
| `fingerprint_batch(urls, delay_seconds=1.0, write_back_to=None)` | Same for a list of URLs, with a polite delay between requests. |

## What it detects

**Site-builder platforms:** GoDaddy Website Builder, WordPress, WordPress + Elementor, Wix, Squarespace, GoHighLevel / LeadConnector funnel, Lovable.dev, Shopify, Webflow, Hand-coded static HTML (detection by absence).

**Booking platforms:** Checkfront, FareHarbor, Hospitable, Beds24, BookingKoala, areservation.com.

Adding a new platform is a single dict entry in `rules.py`. Each rule is one positive signal — a literal string or regex — with a weight and a human-readable description.

## Example output

For a synthetic page running both a GoHighLevel funnel and a Checkfront booking widget:

```json
{
  "url": "https://example-carts.example",
  "platform": "GoHighLevel / LeadConnector funnel",
  "platform_confidence": 1.0,
  "booking_platform": "Checkfront",
  "booking_confidence": 1.0,
  "status": "confirmed",
  "evidence": [
    {
      "platform": "GoHighLevel / LeadConnector funnel",
      "pattern": "backend\\.leadconnectorhq\\.com",
      "description": "LeadConnector backend preconnect (GoHighLevel funnel).",
      "weight": 1.0,
      "matched_text": "preconnect\" href=\"https://backend.leadconnectorhq.com\""
    },
    {
      "platform": "Checkfront",
      "pattern": "[a-z0-9-]+\\.checkfront\\.com",
      "description": "Checkfront subdomain reference (tenant-specific URL).",
      "weight": 1.0,
      "matched_text": "host: \"example-carts.checkfront.com\""
    }
  ]
}
```

The evidence list is the load-bearing field. Anything calling this server can audit *why* a platform was detected, including reporting findings back to a human reviewer.

## Optional vault write-back

If you point the server at an Obsidian vault, `fingerprint(url, write_back_to=<note_slug>)` will update the target note's frontmatter:

- `platform` ← detected site-builder
- `booking_platform` ← detected booking SaaS
- `platform_status` ← `confirmed` | `low-confidence` | `none` | `dns-failed` | `fetch-failed`
- `platform_scan` ← today's date
- An entry is appended to the note's `## Activity Log` section

Notes marked `stage: do-not-contact` are refused — the safety rail prevents accidental edits to off-limits records.

## Installation

Requires Python 3.11+.

```bash
git clone https://github.com/orphicaxiom/praxis-fingerprint.git
cd praxis-fingerprint
pip install -e .
```

## Configuration

For read-only fingerprinting, no env vars needed.

For write-back to an Obsidian vault:

```bash
export PRAXIS_VAULT_PATH=~/Documents/Obsidian/MyVault
export PRAXIS_PROSPECTS_SUBDIR=Prospects
```

### Claude Desktop

```json
{
  "mcpServers": {
    "praxis-fingerprint": {
      "command": "praxis-fingerprint",
      "env": {
        "PRAXIS_VAULT_PATH": "/Users/you/Documents/Obsidian/MyVault"
      }
    }
  }
}
```

### Claude Code

```json
{
  "mcpServers": {
    "praxis-fingerprint": {
      "command": "praxis-fingerprint"
    }
  }
}
```

## Polite-citizen defaults

- User-Agent: `praxis-fingerprint/0.1 (+https://localpraxis.com)`
- 10-second timeout per request
- 1-second delay between requests in batch mode (configurable)
- Follows redirects
- Single attempt per URL — no aggressive retries

## Architecture

```
src/praxis_fingerprint/
├── rules.py     # the detection rule library — one dict entry per platform
├── engine.py    # pure detection logic, no MCP, no I/O for `detect()`
└── server.py    # the MCP layer + optional vault write-back
```

`engine.detect(url, html, headers)` is a pure function. It can be imported and used from any context — CLI script, batch processor, future agent — without spinning up an MCP server. The MCP layer wraps it.

## Tests

```bash
pytest -q
```

15 tests cover the GoDaddy, GoHighLevel + Checkfront double-stack, hand-coded static HTML, Wix, and WordPress + Elementor + FareHarbor cases against synthetic fixture HTML.

## License

MIT.

## Author

Built by [Jim Johnson](https://localpraxis.com), Local Praxis. Forward-deployed engineer; previously at Apple, Meta, GoDaddy, and a medical device manufacturer building ISO 13485-compliant software.
