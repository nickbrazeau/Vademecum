#!/bin/bash
# Installs one release inside the virtual machine (ADR 0047). Runs as root, from the unpacked
# release. One that cannot open everyone's records is not put in use. If the new one does not
# start, the one before it goes back in place.
set -euo pipefail
cd "$(dirname "$0")"
machine="${VADEMECUM_MACHINE:-}"  # Empty. Only the test that runs this file has a folder in place of the whole machine.
root="$machine/opt/vademecum"
copies="$machine/var/backups/vademecum"
new="$root/releases/$(cat RELEASE)"
before="$(readlink "$root/current" || true)"

healthy() {
  local reply until=$((SECONDS + 60))
  for _ in $(seq 60); do
    [ "$SECONDS" -lt "$until" ] || break
    sleep 1
    if reply="$(curl -fsS --noproxy '*' --connect-timeout 2 --max-time 7 --max-filesize 512 --write-out '%{http_code}' \
      http://127.0.0.1:8766/health 2>/dev/null)" && [ "$reply" = '{"status":"ok"}200' ]; then
      return 0
    fi
  done
  return 1
}

newest() { ls -1 "$copies" | grep ^vademecum- | tail -1 || true; }

# Until the switch nothing has changed for anyone.
stay() {
  echo "The new release was not put in use, because $1. ${before##*/} stays as it was." >&2
  exit 1
}

[ "$new" != "$before" ] || stay "that release is already in use"
bash provision.sh

echo "Installing ${new##*/}…"
rm -rf "$new"
trap '[ "$(readlink "$root/current" || true)" = "$new" ] || rm -rf "$new"' EXIT  # What is not in use leaves nothing behind.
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
if [ -n "$before" ]; then
  last="$(newest)"
  if ! systemctl start vademecum-backup 2>/dev/null; then
    # 50: someone's damaged records are not in the copy, see backup.py. That must not keep a repair from everyone else.
    # The code is that of an earlier copy when this one did not even begin. Then there is no new one.
    if [ "$(systemctl show --property=ExecMainStatus --value vademecum-backup)" != 50 ] || [ "$(newest)" = "$last" ]; then
      journalctl -u vademecum-backup -n 8 --no-pager -o cat >&2
      stay "the records could not be copied"
    fi
    echo "The copy made just now is not complete. The installation goes on. ./scripts/host.sh status says what to do about it."
  fi
  copy="$(newest)"
  # Each resident's database is brought up to date at their first request, and the health check opens none. So the new release
  # does it now, in that copy: as Vademecum's own account, which reaches no network and, here, not even the live records.
  echo "Opening everyone's records in that copy with the new release…"
  systemd-run --quiet --pipe --wait --collect --uid=vademecum -p "EnvironmentFile=$machine/etc/vademecum/vademecum.env" \
    -p UMask=0077 -p PrivateTmp=yes -p NoNewPrivileges=yes -p IPAddressDeny=any -p IPAddressAllow=localhost \
    -p "InaccessiblePaths=-/run/dbus -/run/systemd/resolve $machine/var/lib/vademecum" \
    /usr/bin/python3 -I "$root/bin/backup.py" test "$copy" "$new/venv/bin/python" || stay "the check on that copy failed"
fi
ln -sfn "$new" "$root/current"
systemctl restart vademecum-api vademecum-gateway || true
if ! healthy; then
  journalctl -u vademecum-api -u vademecum-gateway -n 20 --no-pager -o cat >&2
  if [ -n "$before" ] && [ "$before" != "$new" ]; then
    ln -sfn "$before" "$root/current"
    systemctl restart vademecum-api vademecum-gateway || true
    if healthy; then echo "The new release did not start. ${before##*/} is running again." >&2
    else echo "Neither release starts. Restore the copy made just now: ./scripts/host.sh restore $copy" >&2; fi
  fi
  exit 1
fi
# Keep this release and the one before it.
for old in "$root"/releases/*; do
  [ "$old" = "$new" ] || [ "$old" = "$before" ] || rm -rf "$old"
done
echo "Running ${new##*/}."
