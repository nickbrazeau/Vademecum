# 0047. The hosted copy runs in a virtual machine on the director's Mac, behind a tunnel

Accepted 23 December 2026 by the program director, who chose their own server over Cloudflare. The [hosting guide](../hosting.md) has the steps. This replaces the Cloudflare copy ([ADR 0017](0017-the-seat-on-cloudflare.md)) for residents. It starts no resident pilot by itself: the [rollout gates](../hosted-pilot.md#proposed-rollout-gates) still apply.

## Decision

```text
 a resident's browser, Claude or ChatGPT
        |  https
        v
 Tailscale's relay: passes sealed traffic on and cannot read it
        |
========|====================== the director's Mac: no open port, no router change ======
        v
 +--------------------- virtual machine (Debian) ----------------------+
 |  Tailscale: https ends here                                         |
 |        v                                                            |
 |  gateway: sign-in, limits. It cannot open a record file             |
 |        v                                                            |
 |  API: records and library. It cannot reach any network              |
 |        v                                                            |
 |  /var/lib/vademecum          nightly copy, sealed copy on the Mac   |
 +---------------------------------------------------------------------+
```

Each layer assumes that the one in front of it has failed.

### 1. The machine sees nothing of the Mac

[Lima](https://lima-vm.io) runs a Debian system image with Apple's own virtualization. No folder is shared, no key is forwarded, and no service of the Mac is reachable from inside. The machine's firewall also refuses the Mac's network address and everything else on the local network. Hosting opens no port on the Mac's network. The Mac reaches the machine through a console with a key made for it.

### 2. One way in

Tailscale Funnel carries the public address to the gateway, inside the machine. The router is not touched, and the home address is not in the public name. Encryption ends inside the machine, so the relay passes on traffic it cannot read. The machine joins as a tagged device with no way to the director's other devices.

A machine that is made again, for example on another Mac, would get a number after its name while Tailscale still lists the old one, and with it an address that nobody knows. The command notices this and stops before it publishes anything or changes a setting.

By default Tailscale's program sends its own log to its maker, with [the start and end of every connection between machines](https://tailscale.com/docs/features/logging). Here it does not. The price is that Tailscale may not be able to help when something fails. The relay still sees which network connects and when.

### 3. Vademecum cannot send anything out

The account that runs Vademecum may not open a connection to any network and may not look up a name. The firewall enforces this and so does each service's own confinement. A blocked attempt is recorded and `host.sh status` reports it. The hosted profile has no reason to make one: PubMed and the case series are off.

### 4. The part strangers can reach cannot open a record file

The gateway answers the internet. It sees the sign-in store and nothing else: residents' databases and the library are not present in its view of the disk, and neither is any other process. It asks the API with the person's own session, as a browser would. The answers pass through it and are neither kept nor logged there. Both run without privileges, on a read-only system, and restart by themselves.

They share one account because they share the sign-in store. Isolation between them is by what each can see, not by account.

### 5. What the gateway refuses

Making the gateway public needed changes that a private one could do without. Each has a test in `test_public_gateway.py` or `test_assistant_sign_in.py`.

| Before | Now |
| --- | --- |
| Any resident could sign everyone out | Signing out everywhere ends one's own sessions only |
| Registering fifty invented assistants locked real ones out | Unused registrations expire oldest first. One that is used or waits for an approval stays |
| An invented "Claude" could collect approvals at its own address | Approvals go only to Claude's and ChatGPT's own addresses, or to an app on the person's computer |
| A request could be any size | Each address accepts what it needs and no more, also when the size is not declared |
| Checking passphrases could hold up the whole server | Two at a time, beside the server's other work |
| The response time told which handles exist | Unknown handles take as long as known ones |
| Wrong attempts were counted by handle only | Also by network address, in memory and never written down |
| Someone who knew a handle could keep its owner out | Five wrong attempts lock a handle for the network they came from. Fifty lock it everywhere |
| Pages carried no instructions for the browser | Nothing loads from elsewhere, and no other site can frame the desk |

### 6. The same software that was tested

Each release installs the versions the tests ran with, and only files that match the recorded digests. A resident's database is brought up to date at their first request, which no health check shows. So the new release first starts its API and its gateway on a copy made just before the switch, and opens every one of them there: as Vademecum's own account, without a network, and without the live files in its reach. If a service does not start there or a database cannot be opened, the release is not put in use. If it fails its health check after the switch, the installer tries the previous release. A forward-only database migration can make the previous release incompatible. Keep the pre-deployment backup. Debian's security updates and Tailscale's own install every day, and the machine restarts at 04:30 when one needs it.

### 7. Copies

A copy of every database is made at 03:30, checked, and kept for 14 days inside the machine. `host.sh backup` brings one to the Mac, encrypted, with its key in the Keychain. `host.sh backup --test` unpacks the newest copy, checks every file, starts the API and the gateway on it and opens every resident's database with the release in use. A restore does the same before it replaces anything, moves the old records aside and ends every session. Time Machine skips the machine's disk, because a backup disk may not be encrypted.

One resident's damaged database does not stop the copy for everyone else. It is left out, the copy's name says how many are missing, and the last copy that still holds a sound version stays in every place until that is settled. If nothing at all is left of records that an older copy holds, a note takes their place. Otherwise their owner would begin an empty desk, which looks sound, and the last copy with those records would go. If the library or the sign-in store is gone or damaged, no copy is made, because nobody could use the rest.

A first library copy and any pre-enrollment refresh send only a checked snapshot without the local sign-ins, and its migration checksums have to match the release. The machine checks the bytes and enrollment again after both services stop. A local worker holds a lock against enrollment and backup across the swap and health check. It tries to return to the previous file on a failed start. A surviving recovery file blocks another change. Once any enrollment exists, including an ended one, only the hosted desk may change the serving library. The command asks before the very first one, because only a copy made before it leads back. The Mac preparation copy never syncs into it.

### 8. People

An invitation lets someone register and nothing more. The director then lets that handle in with a role and an end date. Someone who lost their passphrase gets a one-time code and chooses the new one, so the director never knows it. Suspending someone ends every session at once.

## Why not

- **A Cloudflare tunnel.** Encryption ends at Cloudflare, which could then read the traffic. The director also ruled Cloudflare out.
- **Opening a port on the router.** It publishes the home address and leaves certificates, scanning and floods to a laptop.
- **Running on the Mac directly, or in Docker.** A fault in the gateway would then be a fault on a computer with email, documents and passwords on it.

## Other ways in, compared in December 2026

The private desk already works through a loopback-only SSH forward with `./scripts/host.sh open` before publication. It requires no third party. The hosted kit's only public option remains [Funnel](https://tailscale.com/docs/features/tailscale-funnel). Its name is tied to the tailnet and traffic has bandwidth limits. Check [Tailscale's plan terms](https://tailscale.com/pricing) for a program deployment.

Use a public HTTPS endpoint on port 443 for ordinary remote [Claude](https://support.claude.com/en/articles/11175166-getting-started-with-custom-connectors-using-remote-mcp) and [ChatGPT](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt) connectors. A private network between the director's devices does not provide that endpoint. Managed assistant tunnels are another possible connector route where available. Browser sign-in and the desk still need a reachable address.

**Preferred alternative for evaluation.** Use a program-controlled name and a small public relay. The VM initiates a [WireGuard](https://www.wireguard.com/quickstart/) connection to the relay. The relay forwards TCP 443 over that connection. Only the tunnel interface may reach an HTTPS reverse proxy such as [Caddy](https://caddyserver.com/docs/automatic-https) inside the VM. TLS keys stay there. Keep the proxy separate from records and from the Vademecum account. No home router port, LAN route or shared folder is needed. The relay sees traffic metadata. A compromised relay or DNS account can interfere with traffic or certificate issuance. Evaluate DNS-based validation and [CAA account restrictions](https://letsencrypt.org/docs/caa/).

**Managed alternative for evaluation.** With [Packetriot's custom domain mode](https://docs.packetriot.com/packetriot_cli/), run its client inside the VM. Confirm the certificate and traffic path for that exact configuration. Review the provider's terms, traffic limits and logging. Neither alternative is installed by the kit.

Before a change, check program and network approval, the domain and the recurring cost. Test with synthetic data. Prove isolation, verify certificate renewal, check the gateway's trusted proxy boundary and ensure untrusted forwarded headers cannot defeat per-client throttles. Exercise sign-in, issuer and redirect URLs, long assistant requests, reconnects, withdrawal of access, shutdown and backups. Choose the lasting name before enrollment when possible. A host change may require reconnecting assistants.

The hosted gateway now allows 150 seconds of idle connection time. [Tailscale's proxy code](https://raw.githubusercontent.com/tailscale/tailscale/main/ipn/ipnlocal/serve.go) allows 90 seconds and [Uvicorn's default](https://uvicorn.dev/settings/) is five. Letting the proxy retire the connection first reduces a potential race on reuse. It does not establish the cause of any past failure or change a deadline on an active request.

## What was measured

The full workflow ran over HTTP against the machine with invented people: invitations, enrollment, a source, an assistant's sign-in, a bundle, its podcast, limits, lockout, suspension and a lost passphrase. It ran again with the desk set to its public address and the headers Tailscale adds. The public relay itself was not used.

| Event | Result |
| --- | --- |
| Restart after an update | Back in 11 seconds |
| The machine's process killed | Back in about 13 seconds |
| Gateway killed | Back in about 4 seconds |
| Restore of a copy | Cleared gap and its bundle returned, and every session had ended |
| Lookup in the real library | 7 milliseconds at the median, 0.2 seconds for the broadest questions |
| Twelve people asking broad questions at once | 1 second at worst |
| New release | 40 to 70 seconds |

The copy and its proof were also timed with 150 invented residents of 40 bundles each. That is 476 MB of records, 119 MB of them the shared library. It ran on the Mac itself, which was busy, and not in the machine.

| Step | Result |
| --- | --- |
| The copy | 29 seconds and 142 MB |
| Its proof before a release, which rewrote the bundles of all 150 | 39 seconds, and 0.7 GB of the disk until it ended |
| The next copy when one file is damaged, with 17 older ones to look through | 52 seconds |

## Limits

- **A laptop is not a server.** Closing the lid puts it to sleep. After an unplanned restart the disk stays locked until someone signs in to the Mac, and the desk stays down until then. This suits a first tester or two. It does not suit 150 residents.
- [Funnel](https://tailscale.com/docs/features/tailscale-funnel) has bandwidth limits that the operator cannot change. The public name appears in public certificate lists.
- Someone who guesses at one handle from ten networks at once can keep it from signing in for 15 minutes at a time. Forty wrong attempts from one network do the same to everyone there, and a hospital can be one network. People already signed in are not affected.
- A flood of invented assistants and sign-in requests can hold up new connections while it lasts. Assistants that are already connected go on.
- The director can open anything in the machine, records included. No interface offers it, but nothing technical prevents it. Residents should know that.
- One person operates this. When it stops, only a notice of the [watch](../hosting.md#keep-it-healthy) on the same Mac tells them, while it is turned on and the Mac is awake.
- No institution has approved it. Duke's network, sign-in and records policies have not been applied.
