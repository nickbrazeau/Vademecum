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
- **Use your home network.** Ask Duke IT before you host from theirs.
- About 4 GB of free disk now, and 5 GB kept free after that.

## Set it up

The first two steps are safe to repeat.

1. `./scripts/host.sh create` makes the machine, locks it down and installs Vademecum. The first time takes about ten minutes. After that it starts whenever you sign in to the Mac.
2. `./scripts/host.sh library` gives it a copy of your director library, once. The library on your Mac is only read. From then on the hosted copy is the one that counts: add and hold sources in its browser desk.
3. Make your own director account while only your Mac can reach the desk.
   - In one window run `./scripts/host.sh open` and leave it running. It opens <http://127.0.0.1:8766> on this Mac.
   - In a second window run `./scripts/host.sh invite`. In the browser, go to **First time here**, type the code, and choose a handle and a long passphrase.
   - Run `./scripts/host.sh enroll director YOUR-HANDLE`, then reload the page. Press Ctrl-C in the first window when you are done.
4. `./scripts/host.sh backup` brings an encrypted copy of everything to your Mac.

## Give it a public address

`./scripts/host.sh tunnel` prints three settings to change in Tailscale's admin pages and then a link to approve the machine. It checks the address from outside when it is on.

The address looks like `https://study.your-tailnet.ts.net`. It appears in public certificate lists, so it must not name a person or a hospital. `--name` changes the first word.

`./scripts/host.sh offline` takes the address away at once. Records and accounts stay.

## Invite someone

1. `./scripts/host.sh invite` prints a code for one person, good for seven days. Send it privately.
2. They open the public address, go to **First time here**, and choose a handle and a passphrase. They see nothing yet.
3. Confirm with them which handle is theirs. Then run `./scripts/host.sh enroll resident THEIR-HANDLE --through 2027-06-30`.
4. They add Vademecum to their assistant with the public address followed by `/mcp`, and sign in with the same handle. In Claude this is Settings → Connectors → Add custom connector. ChatGPT offers custom connectors on its business and education plans.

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
- **After changing Vademecum**, run its tests and then `./scripts/host.sh deploy`. If the new version does not start, the old one goes back in place.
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
