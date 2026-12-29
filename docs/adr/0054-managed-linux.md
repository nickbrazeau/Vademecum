# 0054. Stage offline releases on the institution's Linux VM

The director selected a restricted, institution-managed Linux VM on 29 December 2026. The processor and operating system are still to be confirmed. This replaces the Mac as the intended production host under [ADR 0047](0047-hosted-in-a-virtual-machine-behind-a-tunnel.md). The Mac remains available for private testing.

## Decision

Build both Linux x86-64 and ARM64 packages from one committed tree. Use the Debian 13, Python 3.13 and systemd 257 environment of the test VM as a baseline. Every runtime wheel has an exact version and digest. Both builds use the same package versions. Include the compiled desk, both application wheels, the four stock speech files and the synthetic rehearsal. Keep site data and settings out of the release. Transfers and approval of the release digest belong to IT.

No download or system package upgrade happens during installation. The package adds only the application, its service files, settings and dedicated storage. The institution controls accounts, SSH, firewalls, updates, boot, encrypted storage, backups, monitoring and the approved HTTPS tunnel.

Inside the VM the records service, gateway and entry proxy share a loopback network namespace. They have separate filesystem views. A systemd socket bound to 127.0.0.1 on the VM serves the local tunnel. The [socket forwarder](https://manpages.debian.org/trixie/systemd/systemd-socket-proxyd.8.en.html) passes connections into the private network. The services also retain address restrictions and check the actual [network namespace](https://manpages.debian.org/trixie/systemd/systemd.exec.5.en.html) at startup. IT must enforce egress denial for the service account outside these units as well.

Stage and rehearse on disposable data before activation. For an upgrade, close the local entrance, stop writers, take a complete snapshot, and test it using the candidate beside the live files. Switch the release link as one operation. A failed switch attempts the previous release and never restores records automatically. Schema changes only move forward. If the prior release cannot serve safely, keep ingress closed and use the incident procedure.

Managed backup transfers use the same authenticated file format as the Mac test host. The Linux tool processes the archive in blocks so its size does not determine the memory required for encryption. It uses the installed [cryptography library](https://cryptography.io/en/latest/hazmat/primitives/symmetric-encryption/#cryptography.hazmat.primitives.ciphers.modes.GCM). During retrieval the tool holds the output in an anonymous temporary file on encrypted storage. Only after the library authenticates the complete delivery does a separate service get a read-only handle. The key stays with the administrator.

## Limits

Each site still needs a release decision. A test on the Mac cannot establish VM policy, network approvals, off-site recovery, assistant availability or institutional sign-in. The package supplies a single-host service. High availability and scale beyond the tested workload remain open. See the [operator guide](../managed-linux.md).
