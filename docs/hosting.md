# Host Vademecum from your Mac

Vademecum runs in a virtual machine on your Mac. The internet reaches it through a tunnel that ends inside that machine. Your files, your other programs and your home network stay out of its reach. [ADR 0047](adr/0047-hosted-in-a-virtual-machine-behind-a-tunnel.md) explains each protection and its limits.

**Use this for a first tester or two.** A laptop is not a server, and inviting residents still needs the sign-offs in the [rollout gates](hosted-pilot.md#proposed-rollout-gates).

Run every command from the Vademecum folder. `./scripts/host.sh` alone lists them.

## Before you start

`./scripts/host.sh check` looks at these and says what to change.

- **Turn on the Mac's own firewall**, in System Settings → Network → Firewall. Hosting needs nothing opened in it.
- **FileVault on**, so that a stolen Mac gives nothing away.
- **Two-step sign-in on the account you use for Tailscale.** Whoever controls that account can redirect the public address.
- **Keep it plugged in with the lid open.** Closing the lid puts the Mac to sleep, and the desk with it.
- **Confirm program approval and network terms** before hosting from home or an institution. Check the ISP and the terms of any relay plan you intend to use.
- About 4 GB of free disk now, and 5 GB kept free after that.

## Set it up

If the machine already exists, run `./scripts/host.sh status` first. Skip creation and any completed initial copy.

1. `./scripts/host.sh create` makes the machine, locks it down and installs Vademecum. The first time takes about ten minutes. After that it starts whenever you sign in to the Mac.
2. `./scripts/host.sh library` sends a checked copy of the director library once. Sign-ins stay on the Mac. The two copies do not sync. Add or hold sources on the hosted director desk once it is serving users.
3. Make your own director account while only your Mac can reach the desk.
   - In one window run `./scripts/host.sh open` and leave it running. It opens <http://127.0.0.1:8766> on this Mac.
   - In a second window run `./scripts/host.sh invite`. In the browser, go to **First time here**, type the code, and choose a handle and a long passphrase.
   - Run `./scripts/host.sh enroll director YOUR-HANDLE`, then reload the page. Press Ctrl-C in the first window when you are done.
4. `./scripts/host.sh backup` brings an encrypted copy of everything to your Mac.

## Use the private desk without Tailscale

For a terminal on the VM, run `limactl shell --workdir / vademecum` from this Mac. Type `exit` to leave. This uses the existing Lima console and does not publish the desk or expose a folder on the Mac.

While there is no public address, run `./scripts/host.sh open` and visit <http://127.0.0.1:8766> **on this Mac**. Keep the terminal open. Ctrl-C ends the SSH forwarding session. The command refuses a busy port. This requires no domain, Tailscale account or router change. It provides access to the desk from this computer only. A remote assistant cannot connect this way.

## Refresh the library before enrollment

Stop local editing first. Run the following from a tested checkout while the VM is running. Skip deployment if the machine already runs that release.

```sh
./scripts/dev.sh --library --verify
./scripts/host.sh backup
./scripts/host.sh deploy
./scripts/host.sh library --replace
./scripts/host.sh status
./scripts/host.sh backup
./scripts/host.sh backup --test
```

Even one enrollment, including the director's or an ended account, blocks a replacement. The command checks the release's migration checksums and the uploaded bytes. A worker inside the machine takes an exclusive lock, stops both services, checks enrollment and the bytes again, then replaces the database in one rename. It keeps the old file until the desk answers. It attempts to switch back on a failed health check.

**If the terminal disconnects**, let the worker finish. Check `./scripts/host.sh status` before another operation. If a previous library remains at `/var/lib/vademecum/vademecum-common.sqlite3.before`, preserve it. Inspect both services and the library worker with `limactl shell vademecum sudo journalctl -u 'vademecum-library-*' -u vademecum-api -u vademecum-gateway -n 40`. Keep logs private. Check which library is serving and test the backup separately. Never remove a recovery file to force another attempt or restore over current work without the director's explicit request.

## Give it a public address

Only publish at the director’s explicit request after the [rollout gates](hosted-pilot.md#proposed-rollout-gates) are met. `./scripts/host.sh tunnel` prints three settings to change in Tailscale's admin pages and then a link to approve the machine. It checks the address from outside when it is on.

The address looks like `https://study.your-tailnet.ts.net`. It appears in public certificate lists, so it must not name a person or a hospital. `--name` changes the first word.

`./scripts/host.sh offline` takes the address away at once. Records and accounts stay.

### Other ways to reach the VM remotely

The only public route the kit currently installs is [Tailscale Funnel](https://tailscale.com/docs/features/tailscale-funnel). It uses a Tailscale name and has bandwidth limits. Check [plan eligibility](https://tailscale.com/pricing) for institutional use.

For a lasting public address, choose a neutral domain the program controls. The proposed design uses a small relay that forwards encrypted TCP traffic over [WireGuard](https://www.wireguard.com/quickstart/) to [Caddy](https://caddyserver.com/docs/automatic-https) inside the VM. A small [DigitalOcean server](https://www.digitalocean.com/pricing/droplets) starts at $4 per month, plus the domain. The program would maintain both machines.

For less server administration, evaluate [Packetriot with a custom domain](https://docs.packetriot.com/packetriot_cli/). [Paid plans](https://packetriot.com/pricing) start at $5 per month, plus the domain. Confirm the exact TLS termination, logging, client address handling and terms before adoption.

Both alternatives require implementation and a synthetic trial. See [ADR 0047](adr/0047-hosted-in-a-virtual-machine-behind-a-tunnel.md#other-ways-in-compared-in-december-2026) for the required isolation and access tests. Do not forward a router port to the Mac.

## Invite someone

1. `./scripts/host.sh invite` prints a code for one person, good for seven days. Send it privately.
2. They open the public address, go to **First time here**, and choose a handle and a passphrase. They see nothing yet.
3. Confirm with them which handle is theirs. Then run `./scripts/host.sh enroll resident THEIR-HANDLE --through 2027-06-30`.
4. They add Vademecum to their assistant with the public address followed by `/mcp`, and sign in with the same handle. Check connector availability and workspace permissions in [Claude](https://support.claude.com/en/articles/11175166-getting-started-with-custom-connectors-using-remote-mcp) or [ChatGPT](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt).

Tell them before they start: their assistant sees what it works on, under their own account's terms. Vademecum is for general learning questions, never for patients. You can technically open anything stored on your Mac, and backups keep deleted records for a few weeks.

| When | Run |
| --- | --- |
| Someone lost their passphrase | `./scripts/host.sh invite --for HANDLE` |
| Someone should be shut out now | `./scripts/host.sh suspend HANDLE`, and `resume HANDLE` to undo it |
| You want to see who is in | `./scripts/host.sh people` |

## Keep it healthy

- `./scripts/host.sh status` shows what is running, whether the address answers from outside, free disk and the newest copy. Any line that starts with **LOOK** needs you.
- **Once a week**, run `./scripts/host.sh backup`. Now and then run `./scripts/host.sh backup --test`, which proves that the newest copy opens.
- **Security updates** to the machine's own system install by themselves. The machine may restart at 04:30.
- **After changing Vademecum**, run its tests and then `./scripts/host.sh deploy`. The installer tries the previous release if startup fails. A database migration can prevent the older release from opening it. Keep the backup from before deployment.
- **Every month or two**, update the packages Vademecum is built on. They do not update by themselves. Install the new versions in `apps/api/.venv`, run the tests, and run `./scripts/host.sh lock` and `deploy`.

The copies on this Mac are in `~/Library/Application Support/Vademecum Director/Backups/Hosted`. Their key is in your Keychain as "Vademecum hosted backup key". **Without the key the copies cannot be opened**, so save it in your password manager too.

## When something is wrong

| What you see | What to do |
| --- | --- |
| The Mac restarted by itself and the desk is down | Sign in to the Mac. The disk stays locked until you do. |
| The address does not answer | `./scripts/host.sh status`. Then `stop` and `start`. |
| You suspect that someone got in | `./scripts/host.sh offline` first. Then `suspend` the account, or `stop` the machine. |
| Records were lost or damaged | `./scripts/host.sh restore FILE`, with a file from the folder above. It checks the copy first and asks before it replaces anything. |
| This Mac is lost | A copy of the backup folder and its key can be restored on another Mac after `create`. |

## Take it all away

```sh
./scripts/host.sh offline
limactl delete --force vademecum       # every hosted account and record
brew uninstall lima
```

Then remove the machine in Tailscale's admin page and the two entries you added there. The library on your Mac and the encrypted copies stay.
