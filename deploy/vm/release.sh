#!/bin/bash
# Installs one release inside the virtual machine (ADR 0047). Runs as root, from the unpacked
# release. If the new one does not start, the one before it goes back in place.
set -euo pipefail
cd "$(dirname "$0")"
root=/opt/vademecum
new="$root/releases/$(cat RELEASE)"
before="$(readlink "$root/current" || true)"

healthy() {
  for _ in $(seq 60); do
    sleep 1
    curl -fsS -o /dev/null http://127.0.0.1:8766/health 2>/dev/null && return 0
  done
  return 1
}

bash provision.sh

echo "Installing ${new##*/}…"
rm -rf "$new"
install -d "$new"
python3 -m venv "$new/venv"
pip() { "$new/venv/bin/python" -m pip --quiet --disable-pip-version-check "$@"; }
# Exactly the versions the tests ran with, and only files with the recorded digests.
pip install --require-hashes --only-binary :all: -r requirements.txt
pip install --no-deps --no-index ./*.whl
"$new/venv/bin/python" -m compileall -q "$new/venv/lib" || true
cp -R desk RELEASE "$new/"
chmod -R go-w,a+rX "$new"

VADEMECUM_PYTHON="$new/venv/bin/python" VADEMECUM_VOICES_DIR="$root/voices" bash voices.sh >/dev/null
chmod -R go-w,a+rX "$root/voices"

# The database changes with a release and does not change back, so keep a copy from before.
[ -z "$before" ] || systemctl start vademecum-backup
ln -sfn "$new" "$root/current"
systemctl restart vademecum-api vademecum-gateway || true
if ! healthy; then
  journalctl -u vademecum-api -u vademecum-gateway -n 20 --no-pager -o cat >&2
  if [ -n "$before" ] && [ "$before" != "$new" ]; then
    ln -sfn "$before" "$root/current"
    systemctl restart vademecum-api vademecum-gateway || true
    if healthy; then echo "The new release did not start. ${before##*/} is running again." >&2
    else echo "Neither release starts. Restore the copy made just now." >&2; fi
  fi
  exit 1
fi
# Keep this release and the one before it.
for old in "$root"/releases/*; do
  [ "$old" = "$new" ] || [ "$old" = "$before" ] || rm -rf "$old"
done
echo "Running ${new##*/}."
