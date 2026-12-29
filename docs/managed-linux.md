# Vademecum on an institution-managed Linux VM

Use a dedicated VM with a restricted administrative console. The director's Mac is a test device. Keep the institutional tunnel closed during installation and all synthetic exercises. The package includes no site library, resident accounts, production settings or credentials.

## Request from IT

| Item | Starting point for the VM owner |
| --- | --- |
| Runtime | Debian 13 baseline, x86-64 or ARM64, system Python 3.13 with venv, ensurepip and SQLite, systemd 257 with a running system D-Bus, private network and process namespaces, socket-proxyd, curl and flock |
| Capacity | Start from four CPUs and at least the 4 GiB test configuration. Leave additional room for concurrent speech, upgrades and rehearsals. Size disk from observed usage plus release staging, recordings, recovery work and retained copies. The 2 GiB warning floor is an emergency threshold. |
| Account | A dedicated non-login account and private primary group both named `vademecum`, no other group memberships. IT manages privileged access and denies outbound traffic for this account, including DNS. |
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

The first command checks the archive and prerequisites, including a transient process in a private network, before installing files. Staging installs only bundled wheels and tries both services and both voices with no network beyond loopback. The installer fingerprints the installed runtime and generated services and checks them again before stopping any writers. The rehearsal uses two fictional programs, 150 synthetic residents, concurrent requests, service restart, encrypted snapshot, removal and two disposable restores from the decrypted copy. Its temporary files and test key are isolated from the service. Keep the results with the IT change record. None of these commands enroll a real person.

If a phase fails, record its name, failure category and the reported line of `scripts/pilot_rehearsal.py` in that release. The installer suppresses raw service errors and request text. Check the VM's resources for timeouts. The exercise allows one minute per request. Resolve the cause and repeat the entire rehearsal before activation.

## Activate privately

For an approved maintenance window, close upstream ingress, pause other administrative changes and arrange for IT's protected backup. Run from the same unpacked directory

```sh
/usr/bin/python3 -I manage.py activate
/usr/bin/python3 -I manage.py backup
/usr/bin/python3 -I manage.py test-backup
/usr/bin/python3 -I manage.py status --json --verify-files
```

A first activation makes new empty storage. It refuses to adopt an existing installation. The initial address is local only. A later activation stops writers, takes and tests a new complete copy, and switches releases. A failure attempts to restore service with the old code. A release change never replaces the library, enrolls anyone or restores a backup. Keep the earlier release, the earlier package and the pre-switch snapshot.

If the first switch selected its release but startup failed, resolve the reported prerequisite and retry `activate` from that same verified handoff. This retries the selected release without initializing storage again. If the on-disk state is uncertain, preserve it and ask the VM owner to investigate. Never clear a marker or a directory to force a retry.

No command here enables boot services, schedules a backup, configures a tunnel or changes system policy. IT must arrange startup of `vademecum-api.service`, `vademecum-gateway.service`, `vademecum-entry.socket` and either `vademecum-backup.timer` or a managed equivalent. The socket starts the entry service on the first connection. The API runs on a private loopback interface. The VM's local socket forwards only to its gateway. Inspect `/etc/vademecum/vademecum.env` under change control. Preserve the locked storage and model profile, leave optional features off, and use the approved support and terms text.

## Operations and recovery

Use `/usr/bin/python3 -I /opt/vademecum/current/manage.py status --json` for the local operations check. It emits only operational facts and exits nonzero on a detected failure. Add `--verify-files` for a full read of the installed release. A new private trial should report `boot_enabled` and `backup_schedule` as false until IT configures them. A manual copy does not clear a missing schedule.

For a different local systemd timer, specify `--backup-timer NAME.timer`. The schedule check requires an enabled, active timer waiting to start or running `vademecum-backup.service`. IT must verify its interval. An external scheduler needs separate monitoring and cannot be confirmed locally. The most recent complete local copy must be at most 48 hours old. Have a separate monitoring system check for missed reports as well. Exercise failure alerts before opening access.

Use the packaged [pilot guide](hosted-pilot.md) for role verification, program decisions and recovery order. Its development examples assume a checkout. On the VM account operations belong to IT in the service's restricted environment, with the installed Python runtime and the controlled settings file. Keep credentials and invitation codes out of change records. Do not run the developer launcher against the managed directories.

The isolation check reads the running processes' identities, groups, privileges, network namespaces and storage views. It expects only the API to see the records directory, the gateway to see the sign-in directory, and the retained backups to be hidden from all four long-running services. A failed check keeps a new release from entering service. Investigate a changed service account, unit overrides or missing namespace support before reopening ingress.

### Encrypted backup handoff

Run these commands on the VM as an administrator. IT supplies a single base64-encoded 32-byte backup key in a root-only regular file and a dedicated root-only output directory. Use paths controlled by root, with no symlinks, outside the installation, records and local backup trees. Store the key separately from the output. On a trial VM use a disposable key and a local test folder. For a real transfer confirm the intended destination is mounted and approved first.

```sh
release=/opt/vademecum/current
"$release/venv/bin/python" -I -B "$release/protected_copy.py" --key-file "$key_file" --export-to "$destination"
"$release/venv/bin/python" -I -B "$release/protected_copy.py" --key-file "$key_file" --test "$sealed_file"
```

Set `key_file` and `destination` to the approved paths. Set `sealed_file` to the full path of the delivered copy under its original name. Never paste a key into a command. Export first checks the newest previous delivery with the supplied key. It makes a complete snapshot, opens it in an isolated service, encrypts it, reads it back and publishes without overwriting a previous delivery. The second command tests a retrieved copy in isolation. It cannot restore it.

The Linux handoff reads and writes in blocks. It authenticates the entire delivery before letting a checker read it. Allow room on the encrypted backup volume for an extra temporary copy of the compressed archive. The isolated checker uses private space under `/var/tmp` for the compressed file, unpacking and migrations. Keep this on encrypted disk. After staging the compressed file the checker needs at least twice its unpacked size plus 256 MiB free. Leave headroom above the 2 GiB service warning threshold and time recovery with realistic volumes.

The current format supports a single compressed archive of up to 64 GiB minus 32 bytes, the [AES-GCM message limit in section 5.2.1.1](https://nvlpubs.nist.gov/nistpubs/Legacy/SP/nistspecialpublication800-38d.pdf). This limit applies to the database archive. Generated audio can be rebuilt and is excluded. If projected growth approaches the limit, arrange and test an institutional backup method before relying on this workflow.

The encrypted file uses the same authenticated format as the Mac test workflow. Preserve the distinct production key and its recovery instructions with IT. Rotate into a separate destination, retain access to old keys according to policy, and document how a second authorized operator will test a retrieved copy. Files in the delivery folder stay there until IT applies its retention policy.

The VM copies are plaintext database archives on IT's encrypted storage. A local copy and the separate Mac test workflow cannot protect the institution against loss of the VM. Arrange independent encrypted replication with separate key custody, a tested retention and deletion policy and an isolated restore exercise. Preserve deletion marks and current access restrictions. Never use the Mac's test records as production seed data. Require the director's explicit request for a real restore or any account or publication change.

If a switch fails, keep ingress closed until both health and isolation pass. Consult the local unit status and release identifiers. Avoid collecting request text, credentials or database contents. If a forward migration prevents rollback, preserve the current disks, bring up a compatible release in isolation and follow the [restore and deletion procedure](hosted-pilot.md). Do not reconnect until restored sessions have been revoked, later deletions, holds and access changes have been applied, and the director has cleared any unknown history.

## Release decision

Record the tested VM image, CPU, package digest and revision, private rehearsal time, cold boot, load, restore and rollback results. IT must separately check the approved ingress, headers and request limits, both browser and assistant sign-in, log redaction, monitoring, retention and key recovery. Terms, sign-in approval, teaching rights, program review and [pilot sign-offs](hosted-pilot.md#proposed-rollout-gates) remain separate decisions. Keep the VM private until the director explicitly requests otherwise.
