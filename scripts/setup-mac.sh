#!/usr/bin/env bash
#
# Mac setup for praxis-fingerprint.
#
# Symlinks under ~/projects/ to escape any apostrophes in the source path.
#
# Usage:
#     ./scripts/setup-mac.sh

set -euo pipefail

REAL_PATH="/Volumes/Jim's Extra/Projects/praxis-fingerprint"
SYMLINK_PATH="$HOME/projects/praxis-fingerprint"

mkdir -p "$HOME/projects"
if [ ! -L "$SYMLINK_PATH" ]; then
    if [ -d "$REAL_PATH" ]; then
        ln -s "$REAL_PATH" "$SYMLINK_PATH"
        echo "✓ Symlinked $SYMLINK_PATH -> $REAL_PATH"
    else
        echo "⚠  Real path not found: $REAL_PATH"
        echo "   Edit REAL_PATH at the top of this script to match your repo location."
        exit 1
    fi
fi

cd "$SYMLINK_PATH"

if [ ! -d ".venv" ]; then
    python3 -m venv .venv
    echo "✓ Created .venv"
fi
source .venv/bin/activate

pip install --upgrade pip
pip install -e ".[dev]"

pytest -q

echo ""
echo "──────────────────────────────────────────────────────────────"
echo "✓ praxis-fingerprint installed and tested."
echo ""
echo "Next steps:"
echo ""
echo "1. (Optional) Set vault path for write-back to an Obsidian vault:"
echo "     export PRAXIS_VAULT_PATH=~/Path/To/Your/Vault"
echo ""
echo "2. Wire into Claude Desktop. Edit:"
echo "     ~/Library/Application Support/Claude/claude_desktop_config.json"
echo ""
echo "   Add to mcpServers:"
echo '     "praxis-fingerprint": {'
echo "       \"command\": \"$SYMLINK_PATH/.venv/bin/praxis-fingerprint\","
echo "       \"env\": {"
echo "         \"PRAXIS_VAULT_PATH\": \"/path/to/your/vault\""
echo "       }"
echo "     }"
echo ""
echo "3. Restart Claude Desktop. Two tools will appear:"
echo "     - fingerprint(url, write_back_to=None)"
echo "     - fingerprint_batch(urls, delay_seconds=1.0)"
echo "──────────────────────────────────────────────────────────────"
