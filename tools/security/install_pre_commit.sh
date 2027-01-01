#!/bin/sh
# Install the staged-content guard as .git/hooks/pre-commit.
# It does not change core.hooksPath, so the Git LFS hooks of this repository keep working.
set -eu
root=$(git rev-parse --show-toplevel)
hook="$root/.git/hooks/pre-commit"
if [ -e "$hook" ] && ! grep -q "VisionQuality staged-content guard" "$hook"; then
    echo "A different pre-commit hook already exists at $hook; not overwriting it." >&2
    exit 1
fi
cat > "$hook" <<'HOOK'
#!/bin/sh
# VisionQuality staged-content guard (tools/security/check_staged.py)
root=$(git rev-parse --show-toplevel)
for py in python python3 py; do
    if command -v "$py" >/dev/null 2>&1 && "$py" -c "import sys" >/dev/null 2>&1; then
        exec "$py" -I "$root/tools/security/check_staged.py"
    fi
done
echo "pre-commit: no working Python found; refusing to commit without the secret guard." >&2
exit 1
HOOK
chmod +x "$hook"
echo "Installed $hook"
