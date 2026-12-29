# Vademecum on an institution-managed Linux VM

Use a dedicated VM with a restricted administrative console. The director's Mac is a test device. Keep the institutional tunnel closed during installation and all synthetic exercises. The package includes no site library, resident accounts, production settings or credentials.

## Request from IT

| Item | Starting point for the VM owner |
| --- | --- |
| Runtime | Debian 13 baseline, x86-64 or ARM64, system Python 3.13 with venv, ensurepip and SQLite, systemd 257 with network namespaces, socket-proxyd, curl and flock |
| Capacity | Start from four CPUs and at least the 4 GiB test configuration. Leave additional room for concurrent speech, upgrades and rehearsals. Size disk from observed usage plus release staging, recordings, recovery work and retained copies. The 2 GiB warning floor is an emergency threshold. |
| Account | A dedicated non-login account named `vademecum`, its own primary group, no other group memberships. IT manages privileged access and denies outbound traffic for this account, including DNS. |
| Storage | Root owns `/opt/vademecum`, releases and settings. The service owns `/var/lib/vademecum` and `/var/backups/vademecum`, each mode 0700. Supply encrypted storage, no shared host folders, no route back to the test network and a separately protected recovery destination. |
| Operations | Choose a responsible on-call team, downtime window, recovery objectives, boot and backup policies, independent health checks and a notification destination. |
| Network | The application needs no inbound network port. Only the VM's loopback address 127.0.0.1 port 8766 accepts the local tunnel. Reserve a private staging environment and an approved HTTPS origin. Keep the records port inside the private namespace. |

## Build on a connected build machine

Use the tested checkout and its Python environment. Node and npm are needed only here. Use an output folder outside the checkout.

```sh
apps/api/.venv/bin/python -m scripts.managed --out "$HOME/Vademecum-releases"
```

By default this builds both processors from one clean commit. `--arch x86_64` or `--arch aarch64` chooses one. `--voices FOLDER` reuses the four stock files after digest checks. `--cache FOLDER` reads pre-fetched runtime wheels from `wheels-x86_64` and `wheels-aarch64`. The 11 processor-specific x86-64 digests are in `deploy/managed/x86_64.txt`. Refresh them together with the tested versions in `deploy/vm/requirements.txt` after package changes. A mismatch stops the build.

## Validate and stage

IT should verify the archive's SHA-256 digest through a separately authenticated handoff. The companion checksum file alone detects accidental damage. Select the matching architecture with `uname -m`. Unpack as root under `/root` in a new directory. Use a trusted administrative shell with `umask 022`. In the unpacked directory run

```sh
/usr/bin/python3 -I manage.py check
/usr/bin/python3 -I manage.py stage
/usr/bin/python3 -I manage.py rehearse
```

The first command checks the release and prerequisites before writing anything. Staging installs only bundled wheels and tries both services and both voices with no network beyond loopback. The rehearsal uses two fictional programs, 150 synthetic residents, concurrent requests, service restart, snapshot, removal and a disposable restore. Its temporary files are isolated from the service. Keep the results with the IT change record. None of these commands enroll a real person.

## Activate privately

For an approved maintenance window, close upstream ingress, pause other administrative changes and arrange for IT's protected backup. Run from the same unpacked directory

```sh
/usr/bin/python3 -I manage.py activate
/usr/bin/python3 -I manage.py backup
/usr/bin/python3 -I manage.py test-backup
/usr/bin/python3 -I manage.py status --json
```

A first activation makes new empty storage. It refuses to adopt an existing installation. The initial address is local only. A later activation stops writers, takes and tests a new complete copy, and switches releases. A failure attempts to restore service with the old code. A release change never replaces the library, enrolls anyone or restores a backup. Keep the earlier release, the earlier package and the pre-switch snapshot.

No command here enables boot services, schedules a backup, configures a tunnel or changes system policy. IT must arrange startup of the API, gateway, entry socket and entry service, and either the supplied backup timer or a managed equivalent. The API runs on a private loopback interface. The VM's local socket forwards only to its gateway. Inspect `/etc/vademecum/vademecum.env` under change control. Preserve the locked storage and model profile, leave optional features off, and use the approved support and terms text.

## Operations and recovery

Use `/usr/bin/python3 -I /opt/vademecum/current/manage.py status --json` for an authenticated local operations check. It emits only operational facts and exits nonzero on a detected failure. Have a separate monitoring system check for missed reports as well. Confirm the intended backup schedule even if the most recent manual copy is fresh. Exercise failure alerts before opening access.

The VM copies are plaintext database archives on IT's encrypted storage. A local copy and the separate Mac test workflow cannot protect the institution against loss of the VM. Arrange independent encrypted replication with separate key custody, a tested retention and deletion policy and an isolated restore exercise. Preserve deletion marks and current access restrictions. Never use the Mac's test records as production seed data. Require the director's explicit request for a real restore or any account or publication change.

If a switch fails, keep ingress closed until both health and isolation pass. Consult the local unit status and release identifiers. Avoid collecting request text, credentials or database contents. If a forward migration prevents rollback, preserve the current disks, bring up a compatible release in isolation and follow the [restore and deletion procedure](hosted-pilot.md). Do not reconnect until restored sessions have been revoked, later deletions, holds and access changes have been applied, and the director has cleared any unknown history.

## Release decision

Record the tested VM image, CPU, package digest and revision, private rehearsal time, cold boot, load, restore and rollback results. IT must separately check the approved ingress, headers and request limits, both browser and assistant sign-in, log redaction, monitoring, retention and key recovery. Terms, sign-in approval, teaching rights, program review and [pilot sign-offs](hosted-pilot.md#proposed-rollout-gates) remain separate decisions. Keep the VM private until the director explicitly requests otherwise.
