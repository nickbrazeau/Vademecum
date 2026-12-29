# Test Vademecum on a Mac

Vademecum runs in a virtual machine on your Mac. The internet reaches it through a tunnel that ends inside that machine. Your files, your other programs and your home network stay out of its reach. [ADR 0047](adr/0047-hosted-in-a-virtual-machine-behind-a-tunnel.md) explains each protection and its limits.

**This Mac is a test device only.** Use the [managed Linux handoff](managed-linux.md) for the dedicated server. Never run the Mac VM provisioning scripts on an institution's server. They replace system settings. The [rollout gates](hosted-pilot.md#proposed-rollout-gates) still apply.

Run every command from the Vademecum folder. `./scripts/host.sh` alone lists them.

**If this Mac has more than one Vademecum folder**, use only the one with the version the machine runs. `status` names its commit. An older folder can put its own older programs into the machine, and then the desk may stay off. It also cannot open the library on this Mac once a newer one has.

## Before you start

On a Mac that is new to Vademecum, first install [Homebrew](https://brew.sh) as its page says. Then run this in the Vademecum folder:

```sh
brew install python@3.13 node lima
./scripts/dev.sh --check
```

`./scripts/host.sh check` looks at this Mac and says what to change. It cannot see your Tailscale account or whether hosting is approved.

- **Turn on the Mac's own firewall**, in System Settings → Network → Firewall. Hosting needs nothing opened in it.
- **FileVault on**, so that a stolen Mac gives nothing away.
- **Two-step sign-in on the account you use for Tailscale.** Whoever controls that account can redirect the public address.
- **Keep it plugged in with the lid open.** Closing the lid puts the Mac to sleep, and the desk with it.
- **Confirm program approval and network terms** before hosting from home or an institution. Check the ISP and the terms of any relay plan you intend to use.
- 8 GB of free disk to make the machine, and 5 GB kept free after that.

## Set it up

If the machine already exists, run `./scripts/host.sh status` first. Skip creation and any completed initial copy.

1. `./scripts/host.sh create` makes the machine, locks it down and installs Vademecum. The first time takes about ten minutes. After that it starts whenever you sign in to the Mac.
2. `./scripts/host.sh library` sends a checked copy of the director library once. Sign-ins stay on the Mac. The two copies do not sync. Add or hold sources on the hosted director desk once it is serving users.
3. `./scripts/host.sh backup` brings an encrypted copy of everything to your Mac. The first one makes the key to all of them. [Save the key](#keep-the-key-and-a-second-copy) now, and keep this copy. [Before the first enrollment](#before-the-first-enrollment) says why.
4. Make your own director account while only your Mac can reach the desk.
   - In one window run `./scripts/host.sh open` and leave it running. It opens <http://127.0.0.1:8766> on this Mac.
   - In a second window run `./scripts/host.sh invite`. In the browser, go to **First time here**, type the code, and choose a handle and a long passphrase.
   - Run `./scripts/host.sh enroll director YOUR-HANDLE`, then reload the page. Press Ctrl-C in the first window when you are done.
5. `./scripts/host.sh watch --on` has this Mac [look after it](#keep-it-healthy).

## Use the private desk without Tailscale

For a terminal on the VM, run `limactl shell --workdir / vademecum` from this Mac. Type `exit` to leave. This uses the existing Lima console and does not publish the desk or expose a folder on the Mac.

While there is no public address, run `./scripts/host.sh open` and visit <http://127.0.0.1:8766> **on this Mac**. Keep the terminal open. Ctrl-C ends the SSH forwarding session. The command refuses a busy port. This requires no domain, Tailscale account or router change. It provides access to the desk from this computer only. A remote assistant cannot connect this way.

## Before the first enrollment

**The first enrollment ends the chance to send a newer library from this Mac.** Your own counts, and so does one that has ended. `enroll` says so before the very first one and asks for a yes. Keep this order:

1. Finish the library on this Mac, and stop editing it there.
2. Install the tested release.
3. Send the library.
4. Make a copy while nobody is enrolled. Put the file in a folder of its own and leave its name as it is, because copies older than two weeks go by themselves.
5. Only then enroll, yourself first.

Run the following from the tested checkout while the VM is running. Skip deployment if the machine already runs that release. Afterwards bring every other Vademecum folder on this Mac to the same commit, or stop using it.

```sh
./scripts/host.sh backup
./scripts/host.sh deploy
./scripts/host.sh library --replace
./scripts/host.sh status
./scripts/host.sh backup
./scripts/host.sh backup --test
```

**To take a trial evening back**, run `./scripts/host.sh restore FILE` with exactly the copy from step 4. The list of people is empty again, and a newer library can be sent. A restore also undoes everything else since then: accounts, what residents wrote, and sources added in the hosted desk. Once someone has written what they want to keep, it is no way back any more.

`library --replace` makes a copy of the library on this Mac, brings it up to date, checks it and sends it. The library itself stays as it is. The command also checks the release's migration checksums and the uploaded bytes. A worker inside the machine takes an exclusive lock, stops both services, checks enrollment and the bytes again, then replaces the database in one rename. It keeps the old file until the desk answers. It attempts to switch back on a failed health check.

**If the terminal disconnects**, let the worker finish. Check `./scripts/host.sh status` before another operation. If a previous library remains at `/var/lib/vademecum/vademecum-common.sqlite3.before`, preserve it. Inspect both services and the library worker with `limactl shell vademecum sudo journalctl -u 'vademecum-library-*' -u vademecum-api -u vademecum-gateway -n 40`. Keep logs private. Check which library is serving and test the backup separately. Never remove a recovery file to force another attempt or restore over current work without the director's explicit request.

## Give it a public address

Only publish at the director’s explicit request after the [rollout gates](hosted-pilot.md#proposed-rollout-gates) are met. `./scripts/host.sh tunnel` prints three settings to change in Tailscale's admin pages and then a link to approve the machine. It checks the address from outside when it is on.

The address looks like `https://study.your-tailnet.ts.net`. It appears in public certificate lists, so it must not name a person or a hospital. `--name` chooses another first word.

**If `tunnel` says that Tailscale still lists an older machine with this name**, nothing was published. A machine that is made again gets a number, for example `study-1`, and with it another address, which no saved link and no connected assistant knows. Remove the older one in [Tailscale's admin page](https://login.tailscale.com/admin/machines), give this one its name there, and run `tunnel` again. If you accept the number with `--name` instead, `tunnel` keeps to that address from then on.

Tailscale's program sends no log to its maker from here. So Tailscale may not be able to help if you ask them about a fault.

`./scripts/host.sh offline` takes the address away at once. Records and accounts stay, and you can still use the desk from this Mac with `./scripts/host.sh open`. `./scripts/host.sh tunnel` brings the address back.

### Other ways to reach the VM remotely

The only public route the kit currently installs is [Tailscale Funnel](https://tailscale.com/docs/features/tailscale-funnel). It uses a Tailscale name and has bandwidth limits. Check [plan eligibility](https://tailscale.com/pricing) for institutional use.

For a lasting public address, choose a neutral domain the program controls. The proposed design uses a small relay that forwards encrypted TCP traffic over [WireGuard](https://www.wireguard.com/quickstart/) to [Caddy](https://caddyserver.com/docs/automatic-https) inside the VM. A small [DigitalOcean server](https://www.digitalocean.com/pricing/droplets) starts at $4 per month, plus the domain. The program would maintain both machines.

For less server administration, evaluate [Packetriot with a custom domain](https://docs.packetriot.com/packetriot_cli/). [Paid plans](https://packetriot.com/pricing) start at $5 per month, plus the domain. Confirm the exact TLS termination, logging, client address handling and terms before adoption.

Both alternatives require implementation and a synthetic trial. See [ADR 0047](adr/0047-hosted-in-a-virtual-machine-behind-a-tunnel.md#other-ways-in-compared-in-december-2026) for the required isolation and access tests. Do not forward a router port to the Mac.

## Let people in

Before the first invitation, say whom residents can ask and where your program's terms are:

```sh
./scripts/host.sh setting contact "name@example.org"
./scripts/host.sh setting terms "https://example.org/terms"
```

Both then stand on the sign-in pages and on the page that says what is kept. The contact can also be a phone number or a web address.

1. `./scripts/host.sh invite 5` prints five messages. Each has one code, the steps to follow and what a resident must know before starting. Send each privately to one person, and note who got which reference. The messages are not saved anywhere. A code works once, within seven days.
2. `./scripts/host.sh people` lists first who has registered and waits, each with the reference from their message. It tells you whose handle that is.
3. `./scripts/host.sh enroll resident HANDLE HANDLE --through 2027-06-30` lets them in, up to and including that day. A role stays for good, so `enroll director` asks for a yes when there is a director already.

The message asks them to add Vademecum to their own assistant. Check connector availability and workspace permissions in [Claude](https://support.claude.com/en/articles/11175166-getting-started-with-custom-connectors-using-remote-mcp) or [ChatGPT](https://help.openai.com/en/articles/12584461-connecting-custom-mcp-servers-in-chatgpt).

It also tells them that what their assistant reads enters their conversation under their own account's terms, that Vademecum is for general learning questions and never for patients, that you could technically open what is stored, and that copies keep deleted records for a few weeks.

| When | Run |
| --- | --- |
| Someone lost their passphrase | `./scripts/host.sh invite --for HANDLE` |
| Someone should be shut out now | `./scripts/host.sh suspend HANDLE`, and `resume HANDLE` to undo it |
| Someone's last day is near or has passed | `./scripts/host.sh enroll resident HANDLE --through` and the new day. If they graduated or were shut out, run `./scripts/host.sh resume HANDLE` first |
| Someone got the wrong role | `./scripts/host.sh remove HANDLE`, which deletes their records, or `suspend HANDLE`, after which they choose a new handle. Then `invite` and `enroll` again |
| You want to see who is in | `./scripts/host.sh people`. It ends with how many wait and whose access ends within 30 days |

`enroll`, `suspend`, `resume` and `graduate` take several handles. One that does not work is named, and the others go through.

### Change a setting

`./scripts/host.sh setting` lists what you can change without an editor, with its present value: the contact, the address of the terms, and what is off until you turn it on. A change restarts the desk, which is off for a few seconds. If the desk does not start with the new value, the old one comes back. If the command is cut off, run it again.

| To | Run |
| --- | --- |
| Remove the contact or the terms | `./scripts/host.sh setting contact ""` |
| Show residents the weekly topics, once you have approved the list | `./scripts/host.sh setting topics on`, and `off` to undo it |
| Offer residents practice questions, once their [trial](adr/0052-practice-questions-on-a-finished-bundle.md#turning-them-on) is passed and you have decided | `./scripts/host.sh setting questions on`, and `off` to undo it |

A release changes none of these, and a copy does not hold them.

## When someone leaves

1. Ask them to save their records first, at the foot of the desk under **Export or delete my records**.
2. `./scripts/host.sh graduate HANDLE` ends their access and keeps their records. If they come back, `./scripts/host.sh resume HANDLE` undoes it.
3. `./scripts/host.sh remove HANDLE` deletes everything of one person for good: records, sign-in, sessions and connected assistants. It asks for the handle once more, and the desk is off for a few seconds. If it is interrupted, run it again.

Copies still hold the records of someone who was removed or who deleted them in the desk. With one copy a week they are gone from this Mac after 22 days. A second disk gives them up at the first backup that reaches it after 15 days, so plug it in at least once a month. `remove` names both dates. Time Machine keeps encrypted copies as long as it keeps old files. [Restoring a copy](#when-something-is-wrong) on this machine does not bring those records back.

What stays is an ended enrollment and a mark of the deletion, both without a name or a handle. The first keeps the library from being replaced, the second keeps a restored copy from bringing the person back. The machine's own log names the handle for another month at most. It holds nothing the person wrote.

Copies stay longer while [someone's records are damaged](#someones-records-are-damaged). The last one with those is kept, and with it whatever others have deleted since.

## Keep it healthy

- **The watch.** After `./scripts/host.sh watch --on` this Mac checks every 15 minutes what `status` checks, and makes an encrypted copy once a week. A notice appears when something new needs you and when it is over, not each time. It keeps away while another command is at work, so a window with an open question holds it off. After a day a notice and `status` say so. `--off` ends it. It works while you are signed in and the Mac is awake. If no notice appears when you turn it on, allow notifications for Script Editor in System Settings.
- `./scripts/host.sh status` asks the private gateway and its records service for a health response, even before a public address exists. It checks the VM firewall service, nightly timer, last backup result, missing workspace files, free disk and the watch. If a public address exists, the command also checks it from outside. Each **LOOK** line names an action.
- Run `./scripts/host.sh backup --test` after a release and when changing backup disks. It opens the databases in a fresh VM copy beside the live service. It also opens the newest encrypted Mac copy and the last copy delivered to the configured second folder, comparing the databases with their saved digests in memory. Connect the disk first. A missing or incomplete copy makes the test fail.
- **Notes on library texts** that wait for you or your assistant are counted by `status`, when there are any. They are under **New material** on the desk.
- **Security updates** to the machine's own system install by themselves. The machine may restart at 04:30.
- **After changing Vademecum**, run its tests, commit the change, for example with `git commit --all --message "Correct a spoken word"`, and run `./scripts/host.sh deploy`. It names the branch and commit it installs, and stops when the folder has changes that are in no commit. `--anyway` installs them and adds `-changed` to the release's name. Before the switch the new release opens every resident's records in a copy made at that moment. If it cannot open them all, or does not start, it is not put in use, the one before it goes on, and the message says how many did not open or what went wrong. Have the program repaired, then deploy again. With 150 residents this adds one or two minutes, and the desk stays on meanwhile. The installer tries the previous release if startup fails. A database migration can prevent the older release from opening it. Keep the backup from before deployment.
- **If an assistant is refused after an update**, it may still have the old list of tools. Ask the person to refresh Vademecum where they added it, or to remove it there and add it again, and then to start a new chat. The desk says the same under **Settings**.
- **Every month or two**, [update the packages](#update-the-packages) Vademecum is built on. They do not update by themselves, and `status` says so after 60 days.

### Update the packages

Install the new versions on this Mac:

```sh
apps/api/.venv/bin/python -m pip install --upgrade --upgrade-strategy eager -e "apps/api[dev,voices]" -e apps/mcp
```

Then run the four commands of the [preflight](hosted-pilot.md#reproducible-preflight). **If one of them fails, stop here** and have the program repaired. The machine goes on with the versions it has.

If all of them pass, record the versions and install them in the machine:

```sh
./scripts/host.sh lock
git commit -m "Update the packages" deploy/vm/requirements.txt
./scripts/host.sh deploy
```

`lock` writes a list, and `deploy` takes only what is in a commit. If git finds nothing to commit, no package had a new version. Run `deploy` all the same, or `status` keeps asking.

## Keep the key and a second copy

The encrypted copies are on this Mac, and so is the only key to them. If the Mac is lost, every record is lost, unless both are somewhere else too.

1. **The key.** Open **Keychain Access** on this Mac. Spotlight finds it, and it is not the Passwords app. Search for "Vademecum hosted backup key", open it, choose **Show Password**, and save it in your password manager. No Vademecum command ever shows it. **Without the key no copy can be opened.**
2. **A second copy.** Make a folder on an external disk and run `./scripts/host.sh backup --also /Volumes/DISK/Vademecum`. From then on every backup, also the watch's, puts a copy there if the disk is plugged in. After 30 days without one `status` asks for the disk. `./scripts/host.sh backup --only-here` ends this. Keep the disk in another building, and the key somewhere else than the disk.
3. **This folder.** A copy opens only with the version of Vademecum that made it or a newer one. If that version is not on GitHub, copy this folder to the disk too, and again after each `deploy`. Put it inside the folder with the copies, so that it does not take the place of that one when both have the same name.

The copies on this Mac are in `~/Library/Application Support/Vademecum Director/Backups/Hosted`. Those older than two weeks go, but never the last three. On the second disk only the last one always stays. A disk that is seldom there would otherwise keep deleted records for months. The copies on a disk you no longer use stay until you delete them.

Before repeating a delivery, Vademecum looks for the previous file and checks its digest. If a different disk appears at the same path, or the file has changed, the copy on this Mac still completes. Inspect the disk before choosing it again with `--also`. Two folders on this Mac offer no protection against loss of the Mac. Even separate volumes can share one physical device.

The last copy with a sound version of someone's [damaged records](#someones-records-are-damaged) stays too, in both places and whatever its age.

Vademecum never makes a second key while copies exist. If the key is gone from the Keychain, `./scripts/host.sh key` stores the one from your password manager again.

## Move to another Mac

This is also the way back when this Mac is lost. You need a copy, the key and [this folder](#keep-the-key-and-a-second-copy) in the version that made the copy or a newer one.

1. If the old Mac still works, run there `./scripts/host.sh offline`, then `./scripts/host.sh backup --also /Volumes/DISK/Vademecum`, `./scripts/host.sh watch --off` and `./scripts/host.sh stop`. Whatever is recorded after that copy does not move.
2. In [Tailscale's admin page](https://login.tailscale.com/admin/machines), remove the old machine first. Otherwise the new one gets another address, and connected assistants stop working. `tunnel` stops and says so if you forget it.
3. On the new Mac, get this folder with git or from the disk, and [install what it needs](#before-you-start). Then run `./scripts/host.sh check` and `./scripts/host.sh create`. Skip `library`, because it comes with the records. The [contact, the terms and the switches](#change-a-setting) are in no copy, so set them again.
4. Run `./scripts/host.sh key` and paste the key from your password manager. It stays invisible.
5. Run `./scripts/host.sh restore /Volumes/DISK/Vademecum/vademecum-DATE.tar.gz.sealed`. This Mac cannot know who left or was shut out after that copy, so it says what to repeat and leaves the desk off until you type `start`.
6. Run `./scripts/host.sh open`, sign in with your passphrase and look around. Then run `tunnel` for the public address, `backup --also` with the disk's folder, and `watch --on`. If the old address began with another word than `study`, give `tunnel` that word with `--name`.
7. When all is well, [take the old one away](#take-it-all-away).

## When something is wrong

| What you see | What to do |
| --- | --- |
| The Mac restarted by itself and the desk is down | Sign in to the Mac. The disk stays locked until you do. |
| The address does not answer | `./scripts/host.sh status`, then `tunnel`. If that does not help, `stop` and `start`. |
| You suspect that someone got in | `./scripts/host.sh offline` first. Nobody else can reach the desk then. You still can with `./scripts/host.sh open` and your passphrase. Then `suspend` the account, or `stop` the machine. |
| Records were lost or damaged | `./scripts/host.sh restore FILE`, with a copy from [this Mac's folder](#keep-the-key-and-a-second-copy) or the second disk. It checks the copy first and asks before it replaces anything. What ended since then stays ended: who left or was shut out, deleted records, replaced passphrases, and sources put on hold or removed. Repeat what was added since: people let in or renewed, and sources added or activated. If this machine cannot know all that ended, as with a copy from another Mac, it says what to look at and leaves the desk off until you have done so. |
| A restore was interrupted | `./scripts/host.sh start` completes it. |
| `status` says that the newest copy is not complete | See [Someone's records are damaged](#someones-records-are-damaged). |
| Someone cannot open their records | Run `./scripts/host.sh status` and see [Someone's records are damaged](#someones-records-are-damaged). |
| The machine's disk has too little room | `./scripts/host.sh stop`, then `limactl edit --set '.disk="40GiB"' vademecum`, then `./scripts/host.sh start`. |
| This Mac is lost | Remove the old machine in [Tailscale's admin page](https://login.tailscale.com/admin/machines) at once, also so that the new one gets its address. Then go on with step 3 of [Move to another Mac](#move-to-another-mac). |

### Someone's records are damaged

Each resident has a database file of their own. If one is damaged or cannot be read, a copy leaves it out and holds everyone else's. Its name then says how many are missing, for example `vademecum-DATE-without-1.tar.gz`, and `status` and the watch tell you. No message says whose it is, so ask who has trouble with their desk.

1. Run `./scripts/host.sh backup` again. If that copy is complete, the fault has passed. Ask whoever had trouble whether everything is still on their desk.
2. If not, run `stop`, then `start`, then `backup` once more.
3. If it stays, agree with that person on one of these:
   - **Go back.** `./scripts/host.sh restore FILE` with the newest copy that has no `-without-` in its name. It brings back everyone's records as they were then, so everyone loses what they wrote since.
   - **Start anew.** `./scripts/host.sh remove HANDLE`, then `invite` and `enroll`. Everyone else keeps everything. This person begins with an empty desk.

Until then the last copy with a sound version of those records stays in the machine, on this Mac and on the second disk, whatever its age. If you restore a copy that is not complete, it says how many people's records it lacks, and what the machine has of them stays as it is.

**Before the next copy**, the desk refuses to start over if an established workspace disappears. Its presence mark is an empty file outside the resident's folder, under `established`. The service builds marks for existing databases on upgrade and after a restore. Deleting all records deliberately retires the corresponding mark and leaves the deletion history intact. Never clear either directory by hand.

If someone sees an unexpectedly empty desk, preserve earlier copies and investigate immediately. Loss before the first mark, simultaneous loss of both directories, or replacement with a different valid database may escape this check. Protect the last good copy before the usual two-week retention period ends.

## If you are away

Someone else can keep the desk going, at this Mac and signed in as you. **Whoever has this Mac's sign-in can open every resident's records, and so can whoever has a copy and the key.** Choose one person, get the program's agreement in writing, and change the Mac's password when you are back.

They work in the Vademecum folder and need four commands.

| Command | When |
| --- | --- |
| `./scripts/host.sh status` | First, always. It says what is wrong and which command helps |
| `./scripts/host.sh start` | The Mac restarted and they have signed in to it, or `status` says so |
| `./scripts/host.sh offline` | Any sign that someone got in. Then leave everything as it is and reach you |
| `./scripts/host.sh restore FILE` | Records were lost or damaged. Only after speaking with you |

## Take it all away

```sh
./scripts/host.sh offline
./scripts/host.sh watch --off
limactl delete --force vademecum       # every hosted account and record
brew uninstall lima
```

Then remove the machine in Tailscale's admin page and the two entries you added there. The library on your Mac and the encrypted copies stay, also those on a second disk. Delete them too when nobody may keep the records any more.
