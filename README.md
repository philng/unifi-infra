# unifi-infra

The home UniFi network (UCG Fiber) as code, using OpenTofu and the community
[`filipowm/unifi`](https://search.opentofu.org/provider/filipowm/unifi/latest)
provider (v1.1, which supports Zone-Based Firewall). Secrets come from
Bitwarden Secrets Manager and never go into git or plain files in the repo.

## Quick start

```sh
git clone https://github.com/philng/unifi-infra && cd unifi-infra
./bootstrap.sh
```

Before running it you need two things, created by hand because no CLI can
make them: a Bitwarden Secrets Manager **project** with a **machine account
access token** (read & write), and UniFi credentials: an **API key**
(preferred) or a **local admin account** (see [UniFi access](#unifi-access)).
You'll also want your personal Bitwarden login handy for step 4.

`bootstrap.sh` is the single entry point. Every step skips itself when it's
already done, so **rerun it whenever setup was interrupted or after
`git pull`**:

```sh
git pull && ./bootstrap.sh
```

1. Installs mise if it's missing, then the pinned tools (`mise install`).
2. Asks once for the Bitwarden token and project ID, and saves them in the
   macOS Keychain, the Linux Secret Service, or failing those,
   `~/.config/unifi-infra/bws.env` (mode 600, outside the repo).
3. `mise run secrets:setup`: creates only the secrets that are still missing
   (asks for the UniFi credentials, generates the rest, and signs in to Google
   Drive in a browser). Secrets that already exist are kept.
4. Offers to copy the recovery keys into your personal Bitwarden vault
   (`mise run secrets:escrow`, see [Recovery keys](#recovery-keys)). It asks
   only until they're copied.
5. `tofu init`, and checks the encrypted Drive backup remote
   (`mise run backup:move`, then `mise run backup:check`, which also creates
   the `Backups/unifi-infra` folder on Drive on first run). Once the check has
   passed, bootstrap skips it for 7 days.
6. Stage 0: discovery (read-only, rerun every time so it picks up changes),
   generates and protects the read-only import config, then shows the plan.

It never applies anything. Review the plan, then continue with
[Rollout](#rollout), starting at stage 0.

## What it builds

| Network | VLAN | Subnet | Zone | mDNS | Notes |
|---|---|---|---|---|---|
| Default (Mgmt) | 1 | your current LAN, e.g. 192.168.1.0/24 | Internal (built-in) | | Existing. Imported read-only, UniFi gear only |
| Trusted | 10 | 192.168.10.0/24 | Trusted | on | Phones, laptops |
| IoT | 20 | 192.168.20.0/24 | IoT | on | Smart devices, Home Assistant .10, Caséta bridge .11 |
| Cameras | 30 | 192.168.30.0/24 | Cameras | | HomeBase (wired), doorbell |
| Guest | 40 | 192.168.40.0/24 | Hotspot (built-in) | | Internet only, client isolation |
| Homelab | 50 | 192.168.50.0/24 | Homelab | | Proxmox guests |

**Addressing follows your current gateway, one rule for every network:**
`<lan_prefix>.<VLAN>.0/24`, so the third octet always equals the VLAN.
`discover.py` reads `lan_prefix` from your existing Default network. With a
192.168.1.1 gateway that gives the subnets above. Existing networks are matched
to the plan **by name first** (Trusted, IoT, Cameras, Guest, Homelab), then by
VLAN. They're adopted unchanged at stage 1 and moved to the plan's VLAN and
subnet at [stage 2](#stage-2-move-existing-networks-to-the-plan): for example,
an existing IoT on VLAN 30 with 192.168.88.0/24 becomes VLAN 20 with
192.168.20.0/24. The Default network (VLAN 1) and WAN networks are never
touched; on a 192.168.1.x LAN, Default already fits the rule. Home Assistant and the Caséta bridge
get .10 and .11 in the IoT subnet. Run `./bin/tf output addresses` to see the
actual values.

**SSIDs:** `<SSID>` → Trusted (WPA2/WPA3, visible), `<SSID>-IoT` →
IoT (WPA2, plus a Cameras PPSK set by `mise run wifi:ppsk`), `<SSID>-Guest` → Guest.

**Firewall (zone policies, all named `tofu: …`):**

1. Trusted → Mgmt, IoT, Cameras, Homelab, internet: allow
2. IoT → Trusted, Mgmt: block new connections
3. Cameras → every home zone: block new connections. Cameras → internet: allow
4. Home Assistant (192.168.20.10) → Cameras: allow
5. Trusted → Home Assistant TCP 8123: allow
6. Guest → every home zone: block (internet only)
7. Homelab → every home zone: block new connections. Homelab → internet: allow.
   Trusted and Mgmt → Homelab: allow, with return traffic
8. HAOS → Lutron Caséta bridge TCP 8081 (LEAP) and 8083 (pairing): allow.
   Skipped when both are in the same zone (the default, both on IoT), because
   traffic inside a zone is already allowed.
9. IoT, Cameras, Guest → AdGuard Home on Homelab, DNS (TCP/UDP 53) only, once
   AdGuard is set up (see [AdGuard Home](#adguard-home-dns))

**Fixed IPs:** Home Assistant (192.168.20.10) and the Caséta bridge (192.168.20.11)
get DHCP reservations keyed by MAC, so their addresses never change and the
policies above stay correct. You don't need to look up the MACs:
`discover.py` finds both clients by hostname (`homeassistant…`, `lutron…`/
`caseta…`) and writes them to `clients.auto.tfvars.json`. If it can't find one
(or finds several), it says so; then set `mac` in `site.auto.tfvars` (gitignored).

"Block new connections" is two policies per zone pair: `tofu: <a>-to-<b>-replies`
allows return traffic only, and `tofu: <a>-to-<b>` after it blocks the rest. So
replies to connections opened from the other side still get through.

**mDNS reflector:** `multicast_dns = true` on Trusted and IoT (set
`homelab_mdns = true` to add Homelab). The setting is sent when a network is
created and not managed after that, because some consoles keep mDNS on
whatever the API sends (Guest and Homelab come up with it on). `mise run verify`
lists such networks as a `note`, not a failure. To turn mDNS off, or on for a
network that already exists, do it in the UniFi app: *Settings → Networks*,
either on the network itself or under *Global Network Settings → Multicast
DNS*, depending on the console version.

**Guest** is created as a normal ("corporate") network. Zone-Based Firewall
consoles set a network's type from its zone (Guest turns into a guest network
once it is in Hotspot), and changing the type would recreate the network, so
the type is set once and then left to the console. Guest is kept internet-only
by the built-in **Hotspot** zone, which this repo puts it into at stage 3. Nothing can join Guest
before that: its SSID comes at stage 4.

## How existing config is protected

* **Everything already on the controller is imported first** (stage 0), before
  anything is created. `scripts/discover.py` reads the controller (GET only).
  * Objects that match this config (a network with the same name, or else the
    same VLAN; the same SSID name, custom zone name or a `tofu:` policy) are **adopted** into the managed resources instead of being
    duplicated. Their IDs go into `discovered.auto.tfvars.json` and
    `imports.tf` imports each one at the stage that manages it.
  * Everything else (the Default network, other SSIDs, custom zones and
    policies) is imported **read-only**. `protect_generated.py` adds
    `prevent_destroy = true` and `ignore_changes = all` to each one, removes
    its secrets, and removes the empty attributes the generator writes (unused
    WAN, VPN and WireGuard fields), which the provider would reject.
  * WAN and VPN networks and the built-in zones are never managed. Built-in
    zones are only looked up by name.
* **Every network, zone, SSID and device resource has `prevent_destroy`**, so a
  plan that would delete or replace one fails instead of running.
* **Staged rollout** (`mise run stage -- <n>`) follows the build order,
  so each apply changes one layer.
* **State is encrypted** (OpenTofu native AES-GCM, passphrase from Bitwarden),
  because imported Wi-Fi passwords end up in it.
* The HomeBase switch's other port overrides are copied from the controller
  into `switch_ports.auto.tfvars.json`, so managing the HomeBase port can't wipe
  the switch's other ports.

## One-time setup

Only the first two steps are manual. Bitwarden can't create machine accounts
from the CLI, and UniFi credentials come from the console.

1. **UniFi:** Network 9.0.108 or later with Zone-Based Firewall migrated, and
   one way to log in (see [UniFi access](#unifi-access)).
2. **Bitwarden Secrets Manager** (web app): create a project (e.g.
   `unifi-infra`) and a machine account with **read & write** access to it,
   then create an access token for that account.
3. **Everything else is scripted** by `./bootstrap.sh` (see
   [Quick start](#quick-start)). All tooling is pinned in `mise.toml`
   (OpenTofu, the `bws` and `bw` Bitwarden CLIs, rclone, tflint, Python), and
   bootstrap installs [mise](https://mise.jdx.dev) if you don't have it.

### UniFi access

Use **one** of these. Every tool (the provider, `discover`, `snapshot`,
`verify`) picks up whichever is in Bitwarden.

* **API key (preferred):** open the **Network** app on the console (not
  unifi.ui.com's *Site Manager*, whose keys are for the cloud API and won't
  work), then *Settings → Control Plane → Integrations → Create API Key*.
  Needs UniFi Network 9.0.108 or later; if *Integrations* is missing, update
  the Network app first. Sign in as the Owner or a Super Admin. The key is
  shown only once, so paste it straight into `mise run secrets:setup`.
* **Local admin account:** if there's no API key option, the console **Owner**
  creates a dedicated account under *Admins & Users → Create New Admin*. It
  must be a **local-only** account (*Restrict to Local Access Only*, not a UI
  cloud account) and **without 2FA**, because API logins can't answer a 2FA
  prompt. Give it an admin role for the Network application (*Site Admin* or
  *Full Management*), and use it only for this repo. Its password lives only in
  Bitwarden. Owner and cloud accounts usually have 2FA and won't work.

`mise run secrets:setup` (`scripts/secrets_setup.py`) is **idempotent**. It
creates only secrets that don't exist yet and never overwrites or rotates one,
so you can rerun it anytime (`-- --dry-run` shows what it would do).

| Secret key | How it gets its value |
|---|---|
| `UNIFI_API` | asks (default `https://192.168.1.1`) |
| `UNIFI_API_KEY` **or** `UNIFI_USERNAME` + `UNIFI_PASSWORD` | asks which method you use, then for the key or the local admin login (hidden input) |
| `UNIFI_INSECURE` | asks (default `true`, for the console's self-signed cert) |
| `TF_VAR_wifi_passphrase_trusted` | asks for the **current** `<SSID>` password so devices stay connected, or press Enter to generate one |
| `TF_VAR_state_passphrase` | generated (encrypts state, **don't lose it**) |
| `TF_VAR_wifi_passphrase_iot`, `TF_VAR_wifi_passphrase_guest`, `WIFI_PPSK_CAMERAS` | generated: 4 random words from the [EFF word list](https://www.eff.org/dice), e.g. `word-word-word-word` (about 52 bits) |
| `UNIFI_BACKUP_PASSWORD`, `UNIFI_BACKUP_SALT` | generated (Drive backup encryption, **don't lose them**) |
| `RCLONE_CONFIG_GDRIVE_*` | `rclone authorize drive` opens a browser for the Google sign-in (scope `drive.file`, which only covers files rclone creates). The token is stored here, so no `rclone.conf` is needed on any machine |
| `RCLONE_CONFIG_UNIFIBACKUP_*` | crypt remote, with the password and salt run through `rclone obscure` as rclone requires. Its Drive folder isn't a secret: it's `UNIFI_BACKUP_DRIVE_PATH` in `mise.toml` (default `Backups/unifi-infra`) |

### Recovery keys

`TF_VAR_state_passphrase`, `UNIFI_BACKUP_PASSWORD` and `UNIFI_BACKUP_SALT` are
the only way to read the encrypted state and the Drive backups, so keep a
second copy in your **personal** Bitwarden vault:

```sh
mise run secrets:escrow
```

It reads the three keys from Secrets Manager and writes them, as hidden
fields, to one secure note called `unifi-infra recovery keys`, using the pinned
Bitwarden CLI (`bw`). If `bw` isn't logged in or is locked, it asks for your
email, master password and 2FA in the terminal. The master password and
session key are never saved, and the values are never printed. Rerunning it
creates the note, updates it if a key changed, or leaves it alone.
`secrets:setup` (and so `bootstrap.sh`) offers to run it until it has. For a
self-hosted or EU vault, run `bw config server <url>` once first.
If `bw` says *Please update your app*, the pinned version is too old for
Bitwarden's servers: run `git pull && ./bootstrap.sh` to install the version
now pinned in `mise.toml`, then `mise run secrets:escrow`.

`mise tasks` lists everything. The live tasks (`discover`, `plan`,
`snapshot`, `apply`, `verify`, `backup:*`) inject secrets with `bws run`. The
offline ones (`check`, `test`, `lint`) need no secrets.

**Changing a Wi-Fi password:** edit the secret in Bitwarden, then run
`mise run plan` and `mise run apply`. The exception is `<SSID>-IoT`: tofu
ignores that SSID after creation so it can never strip the PPSK key (the
provider has no PPSK support). Edit `TF_VAR_wifi_passphrase_iot` or
`WIFI_PPSK_CAMERAS` in Bitwarden, then run `mise run wifi:ppsk`.

**New random-word passwords for IoT, Guest and the Cameras key** (devices on
them have to be given the new one):

```sh
mise run secrets:rotate-wifi        # new values in Bitwarden, never printed
mise run plan && mise run apply     # Guest SSID
mise run wifi:ppsk                  # IoT password and Cameras key
```

The main Wi-Fi keeps its password unless you change
`TF_VAR_wifi_passphrase_trusted` yourself.

## Rollout

Each stage follows the same loop:

```sh
mise run stage -- <n>   # stages 1-5 only: sets the stage in gitignored site.auto.tfvars
mise run plan           # saves tfplan. Read it!
mise run apply          # snapshots the controller first, then applies exactly that plan
                        # (optional note for the snapshot's name: mise run apply -- "what this changes")
mise run verify         # read-only check that the controller now matches the config
```

The stage lives in `site.auto.tfvars`, not `terraform.tfvars`, so `git pull`
never conflicts with it. Pull and rerun `./bootstrap.sh` before a new stage if
the repo changed.

**Stop if a plan shows `destroy`, `must be replaced`, or any change to an
`existing_*` resource.** The one exception is a `tofu:` policy marked
`tainted` (see stage 3). Nothing here applies itself.

**Fast path, if short outages are fine:** you don't have to stop at every
stage. Set the highest stage you're ready for and run the same loop once; the
plan includes everything from the earlier stages. Do the manual steps of each
stage you skipped afterwards (stage 4: `mise run wifi:ppsk`, `mise run ports:move` for the Caséta bridge,
and `mise run proxmox:tags` for the Home Assistant VM). Stage 5 (optional) needs `homebase_port` set first, so stop
at 4 until you have it. The stop rule above still applies.

### Stage 0: import existing config (no changes to the network)

`./bootstrap.sh` already ran discovery, generated and protected the read-only
import config, and ended with `mise run plan`. Check the inventory in
`discovery/summary.txt` (gitignored), and the plan: it must say
**N to import, 0 to add, 0 to change, 0 to destroy**. Then:

```sh
mise run apply     # snapshot first; also backs up the generated site files to Drive (encrypted)
mise run verify    # stage 0: controller reachable, adopted networks still there
```

The generated files describe your network, so they're gitignored and never
committed. `mise run apply` backs them up, together with the encrypted state,
to the encrypted Drive remote, and `./bootstrap.sh` on another machine brings
them back.

<details><summary>Redo stage 0 by hand (what bootstrap runs)</summary>

```sh
mise run discover -- --homebase-switch-mac <switch-mac>   # MAC optional
./bin/tf plan -generate-config-out=existing.generated.tf  # may print errors; the file is still written
python3 scripts/protect_generated.py existing.generated.tf
mise run plan
```

To start over, delete `existing_imports.tf` and `existing.generated.tf` first.
</details>

### Stage 1: networks

`mise run stage -- 1`. Existing networks that match the plan are imported
**unchanged** (same VLAN and subnet), and the missing networks are created.
New networks have nothing on them, so nothing drops. A new network whose VLAN
an existing network still uses waits until that one has moved: for example,
with an existing IoT on VLAN 30, Cameras (VLAN 30) is created at stage 3.

### Stage 2: move existing networks to the plan

`mise run stage -- 2`. Every network adopted at stage 1 moves to the plan's
VLAN and `<lan_prefix>.<VLAN>.0/24`. If nothing was adopted, the plan is empty:
apply it anyway and move on. Otherwise expect, for each one, an **update
in-place** of `vlan_id` (if it changes), `subnet`, `dhcp_start` and
`dhcp_stop`, and nothing else. Stop if it says `must be replaced`. Default and
the WAN networks aren't touched, so the console stays reachable on Default
throughout.

What happens on a moved network:

* Its gateway address changes and DHCP hands out addresses in the new range.
  Devices pick them up when their lease renews. Reconnect or reboot a device to
  get one right away.
* If its **VLAN** changes, SSIDs and UniFi switch port profiles follow on
  their own, because they point at the network, not at its VLAN number.
  Anything that tags the old VLAN **by number** must be changed by hand: a
  Proxmox VM or bridge tag, a non-UniFi switch or access point, or a device
  set to a VLAN ID.
* Devices with a **static IP** set on the device itself lose connectivity until
  you change them, or switch them to DHCP.
* Fixed IPs (DHCP reservations) you made in the UniFi app for clients on that
  network still point at old addresses. Update them under *Client Devices →
  (client) → Settings → Fixed IP Address*. Home Assistant and the Caséta bridge
  get theirs from this repo at stage 4, already in the new subnet.
* Anything else that references an old address stops matching: port
  forwards, firewall rules you made by hand, DNS records, bookmarks, and
  integrations configured with an IP (Home Assistant integrations, for
  example). Prefer hostnames (`homeassistant.local`) where you can.

Do it when a short interruption on those networks is fine, then
`mise run verify`.

### Stage 3: zones and firewall

`mise run stage -- 3`. Expect 4 custom zones and the `tofu:` policies, plus
any network that had to wait for its VLAN at stage 1 (e.g. Cameras), and an
**update in-place** of Guest's `firewall_zone_id` (it moves into Hotspot).
Afterwards, `mise run verify` checks that Guest is in Hotspot; you can also see
it in *Settings → Security → Zone Matrix*.

If an earlier stage 3 apply stopped with `Provider produced inconsistent result
… connection_states` or `respond traffic not allowed`, just run `git pull`,
then `mise run plan` and `mise run apply` again. The plan replaces the `tofu:`
block policies it marks `tainted` and creates whatever is missing; nothing
else needs cleaning up by hand.

### Stage 4: SSIDs and DHCP reservations

Check that `clients.auto.tfvars.json` has MACs for `haos` and `lutron`
(from discover), then `mise run stage -- 4`. If `<SSID>` already exists it is adopted. The plan will show
it moving to the Trusted network, so its clients reconnect and get 192.168.10.x
addresses. Then:

1. Add the Cameras key: `mise run wifi:ppsk`. It turns on private pre-shared
   keys for `<SSID>-IoT` with two keys, the IoT password on IoT and
   `WIFI_PPSK_CAMERAS` on Cameras, and keeps any other keys you added. If the
   console refuses, it says so: add the key in the UniFi app under *WiFi →
   <SSID>-IoT → Private Pre-Shared Keys* instead.
2. Move devices over a few at a time. Start with the **Caséta bridge**, then
   **Home Assistant**, close together. IoT can't open connections to Default,
   so Home Assistant on IoT can't reach a bridge still on Default. Both end up
   in IoT, where they reach each other directly (no policy needed).
   * Caséta bridge (wired, gets 192.168.20.11): `mise run ports:move`. It finds
     the switch port the bridge is plugged into from the controller's client
     list, shows what it would change, and after you confirm sets that port's
     native network to IoT. It skips uplinks, ports with several devices on
     them (like a Proxmox host; its guests: `mise run proxmox:tags`), the port your computer is on, and Wi-Fi
     devices. Rerunning it is safe. Power-cycle the bridge if it doesn't get
     its new address within a minute.
   * Home Assistant (gets 192.168.20.10): if it's a Proxmox VM,
     `mise run proxmox:tags` sets its VLAN tag to `20` and reboots it (see
     [Proxmox](#proxmox) for the one-time token); on bare metal,
     `mise run ports:move` handles it like the bridge.
   * Once they're on IoT, reboot each one (or renew its lease) so it picks up
     the fixed address. `homeassistant.local` keeps working, since mDNS is on.
     Check the Lutron integration in Home Assistant afterwards: if it was set
     up with the bridge's old IP, update it to 192.168.20.11.

### Putting your other devices on the right network

Once stage 4 is applied, sort out everything else that's connected:

```sh
mise run devices:assign            # only devices it hasn't asked about before
mise run devices:assign -- --all   # go through every device again
```

It lists every connected device with its vendor, current network and whether
it's wired, and suggests a network: the reservations in this config first,
then by name and vendor (cameras → Cameras, smart locks, smart-home gear and TVs → IoT,
servers and VMs → Homelab, phones and laptops → Trusted, UniFi gear stays on
Default, anything unknown → IoT). Players your phone controls (Apple TV,
HomePod, WiiM, Sonos, Chromecast) go on **Trusted**, not IoT: AirPlay, Cast and
their apps need them to reach your phone, and IoT can't start connections to
Trusted. Press Enter to accept, or type `t`, `i`,
`c`, `g`, `h`, `d` (or `s` to skip). Your choices are saved in
`device_assignments.auto.tfvars.json` (gitignored, backed up with the site
files), and `mise run verify` checks them from then on.

Then it shows what it would change and asks first. Wired devices get their
switch port's native network set, with the same safety rules as
`mise run ports:move`. Wi-Fi can't be assigned per device, so for those it
tells you which Wi-Fi (or IoT key) to rejoin with.

### Stage 5: HomeBase port (optional)

You can skip this stage if `mise run verify` already shows the HomeBase on
Cameras: then `mise run devices:assign` has set its port, or it joined Wi-Fi
with the Cameras key. Its cameras connect to the HomeBase, not to your network,
so they need nothing. Stage 5 only makes a wired HomeBase's port part of the
OpenTofu config, so a plan would show if someone changed it.

Set `homebase_port` (`switch_mac`, `port_number`) in `site.auto.tfvars`. Run discover again with
`--homebase-switch-mac` so the switch's current port overrides are captured
(including any port `mise run ports:move` changed),
then `mise run stage -- 5`. The plan should show **only** the HomeBase port changing.
After applying, restart the HomeBase. The jack must run directly to a UniFi
switch or UCG Fiber port, with no unmanaged switch in between.

### Proxmox

Leave the Proxmox host's switch port on the default *Allow All* profile (trunk).
The host itself stays untagged on Default. Guests get a VLAN tag per network
(IoT `20`, Homelab `50`, and so on), which this repo sets for you:

1. **Create an API token** in the Proxmox web UI: *Datacenter → Permissions →
   API Tokens → Add*, user `root@pam`, token ID `unifi-infra`, untick
   *Privilege Separation* (so it can change the bridge and guests), *Add*.
   Copy the secret; it's shown only once.
2. **Save it in Bitwarden:** `mise run secrets:proxmox` (asks for the URL,
   e.g. `https://<proxmox-host>:8006`, the token ID and the secret).
3. **Tag the guests:** `mise run proxmox:tags`. Each guest NIC is matched by
   MAC to the network you picked in `mise run devices:assign`, or to its
   reservation here (Home Assistant → IoT, AdGuard → Homelab). Guests with
   neither, and no VLAN tag yet, go on **Homelab**, so a new VM doesn't stay on
   Default next to your UniFi gear. To keep a guest on Default, choose Default
   for it in `mise run devices:assign`. A tag you set by hand is left alone, and
   `mise run proxmox:tags -- --default-network none` skips unassigned guests.
   `mise run verify` fails for any Proxmox guest still on Default that you
   didn't choose Default for. A container with a fixed IP (set in Proxmox under
   *Network*) keeps it when its VLAN changes, so it would sit on the new network
   with an old address: `proxmox:tags` switches it to DHCP, which hands out its
   reservation (AdGuard: 192.168.50.53). A container already on its reserved
   address, or on DHCP, is left alone. A VM's fixed IP lives inside the VM, so
   set that there.
   It shows the changes and asks first. If `vmbr0`
   isn't VLAN-aware yet it makes it so (the host's networking reloads for a few
   seconds and keeps its address), sets the tags, then offers to reboot the
   changed guests so they get an address on the new network. Rerunning it is
   safe.

If the host doesn't come back after the bridge change, open the Proxmox console,
remove `bridge-vlan-aware yes` from `vmbr0` in `/etc/network/interfaces` and run
`ifreload -a`.

### AdGuard Home (DNS)

Run AdGuard Home on **Homelab** (a Proxmox VM or LXC with VLAN tag `50`, or
`mise run devices:assign` → Homelab for a box with its own port). Then:

```sh
mise run discover     # finds it by a hostname containing "adguard"
mise run plan         # stage 4 or later
mise run apply
```

Discovery records its MAC; set `adguard = { mac = "aa:bb:cc:…" }` in
`site.auto.tfvars` instead if its hostname doesn't contain "adguard". The plan
then gives it a fixed IP, 192.168.50.53 (`adguard.ip` to change), makes every
managed network's DHCP hand it out as the DNS server, and lets IoT, Cameras and
Guest reach it on port 53 and nothing else on Homelab (Trusted and Mgmt can
reach Homelab anyway). Devices pick up the new DNS server when their lease
renews.

* Default (Mgmt) is imported read-only, so its DHCP keeps the gateway as DNS;
  set it in the UniFi app if you want AdGuard there too.
* All DNS now depends on AdGuard: if it's down, names stop resolving. To go
  back to the gateway, set `adguard = { mac = "…", dhcp_dns = false }`.
* `mise run verify` fails if AdGuard (or any reserved device) is connected
  with a different address than its reservation, e.g. a container still on its
  old fixed IP after moving to Homelab: `mise run proxmox:tags` fixes that.

## Keeping the repo safe to publish

The repo is written so it could be made public without exposing your network:

* **In git:** only generic code and the network *plan* (VLAN numbers, subnet
  scheme, firewall intent). No SSID name, MAC addresses, device names,
  controller IDs, passwords or tokens.
* **In Bitwarden:** every secret, plus the SSID name (`TF_VAR_ssid_base`).
* **Gitignored, backed up encrypted to Drive:** the site files discovery
  generates (`existing_imports.tf`, `existing.generated.tf`, `*.auto.tfvars.json`),
  your own overrides in `site.auto.tfvars` (MACs, HomeBase switch, etc.), and
  the OpenTofu state (already encrypted). Use `mise run site:backup` and
  `mise run site:restore`. `mise run apply` backs up automatically.
* **Enforced:** `mise run check:public` (part of CI) fails if a site file, a
  real MAC address or a literal secret is ever tracked. CI runs with read-only
  permissions, no secrets, and actions pinned to exact commits.

Put per-device settings in `site.auto.tfvars`, not `terraform.tfvars`, for example:

```hcl
haos          = { zone = "iot", mac = "aa:bb:cc:dd:ee:ff" }
homebase_port = { switch_mac = "aa:bb:cc:dd:ee:00", port_number = 5 }
```

## Snapshots and restore

`mise run apply` always runs `scripts/snapshot.py` first. If the snapshot
fails, the apply doesn't run. Each snapshot goes in
`snapshots/<UTC timestamp>-<description>/` (gitignored, because it contains Wi-Fi
passwords). The description is your note, if you give one, or else the stage
and what the saved plan changes:

```sh
mise run apply                                  # e.g. 20261204T190312Z-stage4-apply-2add-1chg
mise run apply -- "Apple TV to Trusted"         # e.g. 20261204T190312Z-stage4-apple-tv-to-trusted
mise run snapshot -- --note "before firmware"   # a snapshot without an apply
```

Each snapshot holds:

* `note.txt`: the full note, the stage, the git commit, and every resource
  the plan adds, changes, replaces or destroys.
* `controller.unf`: a full UniFi Network backup made through the controller
  API. If your API key or admin account isn't allowed to make backups, the script stops and
  tells you to download one from the UniFi app into that folder, then rerun
  with `mise run snapshot -- --allow-no-unf`.
* JSON dumps of networks, WLANs, firewall zones and policies, port profiles,
  device port overrides, DHCP reservations and site settings. These are handy
  for diffing before and after (`diff -r snapshots/A snapshots/B`).

**To restore:** in the UniFi app, go to *Settings → Control Plane → Backups*
(on older versions, *Settings → System → Backups*). Choose *Restore*, then
upload `controller.unf`. The console restarts the Network application with the
old config. Then bring OpenTofu's state back in line:

```sh
./bin/tf apply -refresh-only    # accept what's on the controller now
mise run plan                   # shows what tofu would re-apply. Lower `stage` if you don't want that
```

### Off-site backups (encrypted, Google Drive)

Each snapshot is also uploaded to Google Drive through an rclone **crypt**
remote. Contents are encrypted on your machine before upload, so Drive only
ever stores ciphertext. File names stay readable (each snapshot's timestamp
and description, with `.bin` added), so you can tell them apart in Drive. Don't
put secrets in a note. The crypt keys live in Bitwarden. If the remote
isn't set up, or Drive is unreachable, the upload prints a warning and the
apply still runs, because the local snapshot already exists. Don't let a
Drive hiccup stop a network change.

**Where:** the Drive folder `Backups/unifi-infra`, which holds one encrypted
archive per snapshot (`<timestamp>-<description>.tar.gz`) plus `site/` for the site files
and state (`site/<timestamp>.tar.gz` and `site/latest.tar.gz`). Each backup is
a single file because Drive is slow per file, not per byte. To use
another folder, change `UNIFI_BACKUP_DRIVE_PATH` in `mise.toml`, then move
what's already there:

```sh
mise run backup:move -- <old/folder>   # e.g. Backups/unifi-infra
```

The move happens on Drive's side, without downloading or decrypting anything.
Rerunning it is safe. Setups from before this folder was configurable kept it
in Bitwarden (`unifi-backups`). `./bootstrap.sh` runs `mise run backup:move`
without arguments, which moves those backups here and removes that old
Bitwarden entry.

The Google sign-in only covers files rclone created (scope `drive.file`).
So if you already have your own `Backups` folder, rclone can't see it, and
Drive shows a second `Backups` folder next to it. That's harmless. Choose
another `UNIFI_BACKUP_DRIVE_PATH` if it bothers you.

Backups made before names were readable show as scrambled names in Drive.
`./bootstrap.sh` renames them, on Drive's side, without downloading anything;
to do just that step:

```sh
mise run backup:names
```

**Setup:** `mise run secrets:setup` does all of it, including the Google
sign-in. To check it, or to find out why it doesn't work:

```sh
mise run backup:check
```

It lists which rclone settings are in Bitwarden (names only), tests the
Google sign-in while creating the backup folder on Drive if it's missing, then
writes a small encrypted file (`.backup-check`, overwritten each time) and
reads it back. That's three Drive calls, a few seconds each. On failure it
prints rclone's own error and what to do. `./bootstrap.sh` runs the same
check, but skips it for 7 days after it passes.

**Nothing waits forever:** each upload or download in the backup scripts
stops after 5 minutes (`UNIFI_BACKUP_TIMEOUT` in `mise.toml`), stalled
connections give up after a minute, and long transfers print a progress line
every 15 seconds. The site backup at the end of `mise run apply` runs after
the apply has finished and the state is saved, so if it fails or you press
Ctrl-C there, your network and local state are fine: rerun just that step
with `mise run site:backup` (and `mise run backup:check` if it keeps
failing).

**If Drive is slow:** each rclone call takes a few seconds on its own, mostly
because every call refreshes the sign-in and Google throttles rclone's
shared, built-in app. For the biggest speed-up, use your own Google app
(optional, free):

1. In the [Google Cloud console](https://console.cloud.google.com/):
   1. **Create a project:** project picker at the top → *New project* → any
      name (e.g. `homelab-rclone`) → *Create*, then select it.
   2. **Enable the Drive API:** *APIs & Services → Library* → search
      **Google Drive API** → *Enable*.
   3. **Set up the OAuth consent screen:** *APIs & Services → OAuth consent
      screen* (it opens *Google Auth Platform*) → *Get started*:
      * *App information:* any app name (e.g. `homelab-rclone`) and your
        email as the support email → *Next*.
      * *Audience:* **External** → *Next*.
      * *Contact information:* your email → *Next*.
      * Agree to the policy → *Continue* → *Create*.
      * *Audience* page: under *Test users* → *Add users* → your Google
        address → *Save*. Then under *Publishing status* → *Publish app* →
        *Confirm*, so the sign-in doesn't expire after 7 days.
      You don't need to add scopes or submit the app for verification. When
      you sign in later, Google may warn "Google hasn't verified this app";
      choose *Advanced* → *Go to … (unsafe)*, since it's your own app.
   4. **Create the client:** *Clients* → *Create client* → application type
      **Desktop app** → any name → *Create*. Copy the client ID and client
      secret.
2. Run `mise run secrets:drive-client`. It asks for the client ID and secret
   (the secret isn't shown), signs in to Drive again with your app (opens a
   browser), and saves `RCLONE_CONFIG_GDRIVE_CLIENT_ID`,
   `RCLONE_CONFIG_GDRIVE_CLIENT_SECRET` and a new `RCLONE_CONFIG_GDRIVE_TOKEN`
   in Bitwarden (a sign-in only works with the app that made it). Nothing is
   saved if you cancel the sign-in. Rerun it any time to change the client.
3. Run `mise run backup:check`.

What to know when switching apps:

* **Older backups become invisible to rclone.** The `drive.file` scope only
  covers files made by the *same* app, so backups uploaded with rclone's
  built-in app stay in your Drive but rclone can no longer list or restore
  them. The first backup with your app creates a fresh `Backups/unifi-infra`
  folder next to the old one. If you need something from the old one,
  restore it before switching. Otherwise you can delete the old folder in
  Drive once a new backup exists.
* **Reusing the app across your homelab is fine.** One OAuth client can sign
  in any number of rclone installs (VMs, containers): give each one the same
  client ID and secret, and its own `rclone authorize drive` sign-in. They
  share the project's Drive quota, which is far above home use. Because
  `drive.file` access is per app, every install using it can see files the
  others created, so give each its own folder and its own crypt password.
  Keep the client ID and secret in Bitwarden; for this repo they must be in
  this repo's Secrets Manager project (copy them in if you keep a shared
  homelab project).

To use a different rclone remote name, change `UNIFI_BACKUP_REMOTE` in
`mise.toml` and the `RCLONE_CONFIG_<NAME>_*` keys to match.

**To restore from Drive:**

```sh
mise run backup:list                          # snapshots on Drive
mise run backup:restore -- 20261204T002441Z   # decrypts into snapshots/20261204T002441Z-<description>/
```

The timestamp alone is enough; the restore prints the snapshot's `note.txt`.

Then restore `controller.unf` as described above. On a fresh machine you only
need mise and the Bitwarden access token: the Drive sign-in lives in Bitwarden
too.

### Second copy: UniFi cloud backup

Also turn on the console's own backups as an independent copy. In the UniFi
app, go to *Settings → Control Plane → Backups*, enable **Cloud Backups**, and
keep **Automatic** local backups on (weekly or daily). Those are stored with
your UI account and restore straight from the same screen. They don't depend
on this repo, your laptop or Drive.

Delete old local snapshot folders when you no longer need them. The encrypted
Drive copies remain.

## Testing

**What runs on every PR (GitHub Actions, `.github/workflows/ci.yml`; docs-only PRs are skipped, and nothing reruns on merge to save minutes)**,
using the same pinned tools through `mise run check`:

* `tofu fmt -check`: formatting
* `tflint`: lint, with the Terraform recommended ruleset
* `tofu validate`: syntax and types
* `tofu test`: offline plan tests against a mocked UniFi provider. They cover
  stage 0 creating nothing, the full network plan (VLANs, subnets, mDNS,
  Homelab isolation policies, SSIDs), HAOS on Homelab with Caséta on IoT
  (allow-before-block ordering), keeping the HomeBase switch's other ports,
  fixed IPs from discovered MACs, subnets following your gateway, and an
  existing network keeping its VLAN and subnet at stage 1 and moving to the
  plan's from stage 2 (with the reservations following), and a new network
  waiting while an existing one still holds its VLAN.
* Python unit tests (`tests/test_*.py`): parsing the Drive sign-in, matching existing networks by name then VLAN, the
  recovery-key note, and setting the stage.

Run the same checks locally with `mise run check`.

**What CI can't cover:** CI can't reach your controller. It can't prove the
controller accepts a change or that devices behave as expected afterwards.
That's what the live loop is for. `plan` shows exactly what would change,
`apply` takes a snapshot first, and `verify` (`scripts/verify.py`, read-only)
confirms on the real controller that each network has the right VLAN, subnet
and mDNS on where planned, each zone has its network, every `tofu:` policy is present
and enabled, each SSID is on the right network, the reservations have the
right fixed IPs, and the HomeBase port is on Cameras. It exits non-zero on any
mismatch.

## Layout

| File | Purpose |
|---|---|
| `versions.tf` | provider pin, state encryption |
| `providers.tf` | provider (credentials from env via `bws run`) |
| `variables.tf`, `terraform.tfvars` | settings and default stage (generic only) |
| `site.auto.tfvars` | your device-specific overrides and current stage (gitignored) |
| `scripts/site_sync.sh` | back up / restore gitignored site files and state to Drive |
| `scripts/check_public_safe.py` | CI guard: nothing network-identifying or secret in git |
| `networks.tf`, `zones.tf`, `policies.tf`, `wlans.tf`, `clients.tf`, `devices.tf` | the network plan |
| `imports.tf` | adopts existing objects that match the plan |
| `existing_imports.tf`, `existing.generated.tf` | generated at stage 0: everything else, read-only |
| `scripts/discover.py` | read-only controller inventory, writes the import files |
| `scripts/protect_generated.py` | adds `prevent_destroy`/`ignore_changes`, removes secrets and empty attributes |
| `scripts/secrets_setup.py` | creates missing Bitwarden secrets (`mise run secrets:setup`) |
| `scripts/secrets_escrow.py` | copies the recovery keys to your personal vault (`mise run secrets:escrow`) |
| `scripts/drive_client.py` | switches Drive backups to your own Google app (`mise run secrets:drive-client`) |
| `scripts/wlan_ppsk.py` | puts the Cameras key on the IoT SSID (`mise run wifi:ppsk`) |
| `scripts/move_ports.py` | moves wired reserved devices to their network by their switch port (`mise run ports:move`) |
| `scripts/assign_devices.py` | suggests and applies a network for each connected device (`mise run devices:assign`) |
| `scripts/proxmox_tags.py` | sets Proxmox guests' VLAN tags (`mise run proxmox:tags`) |
| `scripts/proxmox_secret.py` | saves the Proxmox API token in Bitwarden (`mise run secrets:proxmox`) |
| `scripts/set_stage.py` | sets the rollout stage in `site.auto.tfvars` (`mise run stage -- <n>`) |
| `scripts/unifi_api.py` | shared API client (API key or local admin login) |
| `scripts/backup_move.sh` | moves Drive backups to the configured folder (`mise run backup:move`) |
| `bin/backup-path-env` | points the crypt remote at `UNIFI_BACKUP_DRIVE_PATH` (used by `bin/tf-env`) |
| `scripts/apply.sh` | snapshot, apply the saved plan, back up site files (`mise run apply`) |
| `scripts/backup_names.sh` | gives older Drive backups readable names (`mise run backup:names`) |
| `scripts/backup_restore.sh` | downloads and decrypts one snapshot (`mise run backup:restore`) |
| `scripts/backup_check.sh` | diagnoses the Drive backup remote (`mise run backup:check`) |
| `scripts/snapshot.py` | pre-apply `.unf` backup and JSON dump, uploaded encrypted to Drive |
| `scripts/verify.py` | read-only post-apply check against the controller |
| `bootstrap.sh` | one-command, resumable setup (see Quick start) |
| `bin/tf`, `bin/tf-env` | run `tofu` or any command with Bitwarden secrets injected |
| `bin/bws-creds` | loads the saved Bitwarden token and project ID (keychain or 600 file) |
| `mise.toml` | pinned tools and tasks |
| `.github/workflows/ci.yml`, `.tflint.hcl` | CI checks |
