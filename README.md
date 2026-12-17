# unifi-infra

The home UniFi network (UCG Fiber) as code, using OpenTofu and the community
[`ubiquiti-community/unifi`](https://search.opentofu.org/provider/ubiquiti-community/unifi/latest)
provider (pinned to 0.70.1; it supports Zone-Based Firewall and IPS). Secrets
come from Bitwarden Secrets Manager and never go into git or plain files in
the repo.

**Coming from the filipowm/unifi provider?** Run the one-time switch first,
see [Switching provider](#switching-provider).

## Quick start

On a new machine:

```sh
git clone https://github.com/philng/unifi-infra && cd unifi-infra
./bootstrap.sh
```

After every `git pull`:

```sh
git pull && ./bootstrap.sh
```

`bootstrap.sh` is the single entry point. Every step skips itself when it's
already done, so it's safe to rerun at any time:

1. Installs mise if it's missing, then the pinned tools (`mise install`), and
   the shared tools [bws-kit](https://github.com/philng/bws-kit) and
   [drive-backup](https://github.com/philng/drive-backup) at pinned versions
   and checksums (`scripts/tools.sh`, into `.tools/`).
2. Asks once for the Bitwarden token and project ID, and saves them in the
   macOS Keychain, the Linux Secret Service, or failing those,
   `~/.config/unifi-infra/bws.env` (mode 600, outside the repo).
3. `mise run secrets:setup`: creates only the secrets that are still missing.
   Secrets that already exist are kept.
4. Offers to copy the recovery keys into your personal Bitwarden vault
   (see [Recovery keys](#recovery-keys)) until they're copied.
5. `tofu init`. If it wrote a new or changed `.terraform.lock.hcl`, it tells
   you to commit it (see [Provider checksums](#provider-checksums)).
6. Sets up the encrypted Drive backup (`mise run backup:setup`), then checks
   it (`mise run backup:check`; skipped for 7 days after it passes). See
   [Off-site backups](#off-site-backups-encrypted-google-drive).
7. Restores the site files from Drive if this machine has none, reruns
   discovery (read-only), refreshes the read-only import config, and shows the
   plan.

It never applies anything. With nothing changed on either side, the plan says
**No changes**.

For a first-time setup from scratch, see [One-time setup](#one-time-setup).

## Day to day

Every change follows the same loop:

```sh
mise run plan
```

```sh
mise run apply
```

```sh
mise run verify
```

* `plan` saves `tfplan`. Read it before applying.
* `apply` takes a snapshot of the controller first (see
  [Snapshots and restore](#snapshots-and-restore)), applies exactly that saved
  plan, then backs up the site files to Drive. To give the snapshot a readable
  name, add a note: `mise run apply -- "Apple TV to Trusted"`.
* `verify` is a read-only check that the controller matches the config. It
  exits non-zero on any mismatch.

**Stop if a plan shows `destroy`, `must be replaced`, or any change to an
`existing_*` resource.** Every network, zone and SSID has `prevent_destroy`,
so such a plan usually fails on its own, but read it anyway.

Common tasks:

| What | Command |
|---|---|
| Put a new device on the right network | `mise run devices:assign` |
| Go through every device again | `mise run devices:assign -- --all` |
| Put new Proxmox guests on their VLAN | `mise run proxmox:tags` |
| Give a device a fixed address and name | one line in `fixed_clients`, see [Fixed addresses and names](#fixed-addresses-and-names) |
| Re-read the controller (new AdGuard box, renamed client) | `mise run discover` |
| See which devices may be bypassing AdGuard | `mise run dns:check` |
| Snapshot without applying | `mise run snapshot -- --note "before firmware"` |
| List backups on Drive | `mise run backup:list` |
| Everything else | `mise tasks` |

The live tasks inject secrets with `bws run`. The offline ones (`check`,
`test`, `lint`) need no secrets.

## Networks

| Network | VLAN | Subnet | Zone | mDNS | What goes on it |
|---|---|---|---|---|---|
| Default (Mgmt) | 1 | your gateway's LAN, e.g. 192.168.1.0/24 | Internal (built-in) | | UniFi gear and the Proxmox host. Imported read-only |
| Trusted | 10 | 192.168.10.0/24 | Trusted | on | Phones, laptops, and devices you control from a phone app |
| IoT | 20 | 192.168.20.0/24 | IoT | on | Cloud-only smart devices, Home Assistant .10, Caséta bridge .11 |
| Cameras | 30 | 192.168.30.0/24 | Cameras | | eufy HomeBase (its cameras connect to it), doorbell |
| Guest | 40 | 192.168.40.0/24 | Hotspot (built-in) | | Visitors: internet only, client isolation |
| Homelab | 50 | 192.168.50.0/24 | Homelab | | Proxmox guests, AdGuard Home .53 |

**Addressing** follows one rule: `<lan_prefix>.<VLAN>.0/24`, so the third
octet always equals the VLAN. `discover.py` reads `lan_prefix` from the Default
network (192.168 here). The Default network and the WAN networks are never
changed. `./bin/tf output addresses` prints the actual values.

**SSIDs:**

* `<SSID>` → Trusted (WPA2/WPA3).
* `<SSID>-IoT` → IoT with the IoT password, or Cameras with the Cameras key
  (see [Cameras key on the IoT Wi-Fi](#cameras-key-on-the-iot-wi-fi)).
  2.4 GHz only.
* `<SSID>-Guest` → Guest.

### Which network for a device

* **Trusted:** phones and laptops, and anything you set up or control from a
  phone app at home: Apple TV, HomePod, WiiM, Sonos, Chromecast, smart locks,
  the Speediance. Their apps find the device on the local network and the
  device has to connect back to your phone, which IoT isn't allowed to do. On
  IoT they show as offline in the app, or AirPlay and Cast stop working.
* **IoT:** things that only talk to the cloud or to Home Assistant: plugs,
  sensors, thermostats, bulbs, the Caséta bridge, Home Assistant itself.
* **Cameras:** the HomeBase and the doorbell. Join with the Cameras key.
* **Homelab:** servers, VMs and containers. New Proxmox guests land here (see
  [Proxmox](#proxmox)).
* **Default:** UniFi gear and the Proxmox host only.
* **Guest:** visitors.

`mise run devices:assign` suggests a network for each connected device using
the same rules, and moves wired ones (see [Moving devices](#moving-devices)).

### Firewall

Zone policies, all named `tofu: …`. Between zones, the console blocks new
connections unless a policy allows them, so "blocked by default" below needs
no policy:

1. Trusted → Mgmt, IoT, Cameras, Homelab, internet: allow (Home Assistant on
   TCP 8123 included)
2. IoT → Trusted, Mgmt: blocked by default. IoT → internet: allow
3. Cameras → every home zone: blocked by default. Cameras → internet: allow
4. Home Assistant (192.168.20.10) → Cameras: allow
5. Guest → every home zone: blocked by default (internet only)
6. Homelab → every home zone: blocked by default. Homelab → internet:
   allow. Trusted and Mgmt → Homelab: allow
7. Home Assistant → Caséta bridge TCP 8081 (LEAP) and 8083 (pairing): allow.
   Skipped when both are in the same zone (both on IoT, as now), because
   traffic inside a zone is already allowed.
8. IoT, Cameras, Guest → AdGuard Home on Homelab, DNS (TCP/UDP 53) only
9. IoT, Cameras, Homelab → the gateway itself (each network's .1, where the
   console's web UI, SSH and API also answer): only DNS (TCP/UDP 53), DHCP
   (UDP 67), NTP (UDP 123) and mDNS (UDP 5353, for the mDNS reflector).
   Ping, IPv6 neighbour discovery and multicast are left alone. Trusted and
   Mgmt keep full access, and UniFi already limits Guest. If something on
   those networks has to manage the console (Home Assistant's UniFi
   integration, for example), set `gateway_lockdown = false` in
   `site.auto.tfvars`. These are the only block policies, because the
   gateway is reachable by default.

Each allow (except towards the internet) has the console add its return
policy, so replies get back into a zone that is otherwise blocked. You can see
the result in the UniFi app under *Settings → Security → Zone Matrix*.

`mise run verify` checks every "blocked by default" pair as if the `tofu:`
policies weren't there, and fails if anything in the Zone Matrix would let the
traffic through.

Order matters: in each zone pair the allows have to run before the blocks.
The provider can't reorder policies (the console puts each new one at the
end of its pair), so OpenTofu creates every block after every allow, and
`mise run verify` checks the order on the console. If it reports a pair out of
order, drag the policies into the order it prints in the Zone Matrix.

### Intrusion prevention

IPS (*Settings → CyberSecure → Protection* in the UniFi app) is on in
blocking mode for every network, Default included. It matches the real-threat
categories: malware, botnet control, exploits, scanners and known-bad hosts.
It leaves out the noisy ones that mostly flag normal home traffic: policy,
info, hunting and JA3 (ordinary apps and smart-home devices), DNS (AdGuard's
encrypted upstreams), SCADA (Home Assistant integrations like Modbus), ICMP
info, P2P, games, chat, "inappropriate" and Tor.

OpenTofu manages it (`security.tf`), so it's set by `mise run apply` like
everything else. Only the mode, the networks, the categories, advanced
filtering (manual, without which the console ignores the rest) and memory
optimization are set. Everything else in the setting (alert suppressions and
allow-list entries you add in the app, ad blocking, the honeypot) stays as the
console has it. If a device you trust gets blocked, suppress that alert in the
app (*Settings → CyberSecure → Protection*, or from the alert itself).

To log matches without blocking, change the categories, or turn IPS off, set
`ips` in `site.auto.tfvars` (`mode` is `ips`, `ids` or `disabled`), then plan
and apply:

```hcl
ips = { mode = "ids" }
```

Use only category names the console offers: it drops names it doesn't know,
and the apply then fails.

### Fixed addresses and names

Every network uses the same pattern, so an address tells you what it is:

| Last octet | Used for |
|---|---|
| .1 | the gateway |
| .2 to .9 | network gear |
| .10 to .49 | fixed devices: Home Assistant .10 and the Caséta bridge .11 on IoT, then your own |
| .50 to .99 | spare fixed addresses; AdGuard Home is .53 on Homelab (53 is the DNS port) |
| .100 to .254 | DHCP pool for everything else |

Each fixed device gets a DHCP reservation keyed by MAC and a local DNS name,
`<name>.home.arpa` (`home.arpa` is the domain set aside for home networks).
Use the name, not the address, when you point something at a device: a
bookmark, a network share, an integration. The built-in ones are
`homeassistant.home.arpa`, `caseta.home.arpa` and `adguard.home.arpa`.
`./bin/tf output addresses` lists every name with its address.

**To add a device,** let the controller fill in its details. This finds the
connected device named or with hostname `pve`, and writes its line to
`site.auto.tfvars` with its MAC, network and current last octet (add
`-- --match <pattern>` if its name differs, `--host <n>` to pick the address).
If the file already has a line for that name, it's replaced (keeping its
`label`), so rerunning it is safe:

```sh
mise run fixed:add -- pve
```

Or add the line to `fixed_clients` in `site.auto.tfvars` yourself
(gitignored, because it holds MACs). The key is its name, `host` is the last
octet, and `label` (optional) is what the UniFi app shows:

```hcl
fixed_clients = {
  files = { network = "homelab", host = 20, mac = "aa:bb:cc:dd:ee:ff" }
  pve   = { network = "default", host = 5, mac = "aa:bb:cc:dd:ee:00", label = "Proxmox host" }
}
```

That gives `files.home.arpa` at 192.168.50.20 and `pve.home.arpa` at
192.168.1.5. `network` is `trusted`, `iot`, `cameras`, `guest`, `homelab` or
`default`, and `host` must be from 2 to 99. On `default`, whose DHCP pool the
console manages, any host from 2 to 254 is allowed: a device with a static IP
set on itself, like the Proxmox host, keeps its address and just gains the
name (give its current last octet as `host`). A plan that gives two devices the
same address fails and names the clash. Then plan and apply as usual, and
restart the device (or reconnect it) so it picks up its address. `mise run
devices:assign` shows each device's MAC.

**Every other device gets a name too, automatically.** Each network's domain
is `home.arpa`, so when a device gets its address by DHCP the gateway answers
`<its hostname>.home.arpa`. A Proxmox guest called `jellyfin` is
`jellyfin.home.arpa` once it has an address, with nothing to add here. The
name follows the hostname the device sends, so rename the guest (or set its
hostname) to change it. A device with an IP set on itself sends no hostname,
so give it a fixed address above instead. A fixed device answers to both
its name above and its hostname. Devices pick up the name when they next
renew their address (within a day), or straight away when restarted. Default
isn't managed here, so its devices only get these names if you set *Domain
Name* to `home.arpa` on Default in the UniFi app (*Settings → Networks →
Default*).

The console itself is `unifi.home.arpa`, at the gateway's address on Default
(set `console_name` in `site.auto.tfvars` to call it something else, or
`null` for no name). The bare name `unifi` works too, like any other short
name with no dot in it (a device's hostname, for example).

The gateway answers all of these names. AdGuard is the first DNS server on
every network, so it has to pass `home.arpa` and short names on to the
gateway. Set that up once, and run it again if you set it up before short
names were added (it adds two upstream rules in AdGuard and keeps the others;
the AdGuard login comes from [AdGuard Home](#adguard-home-dns)):

```sh
mise run adguard:local-dns
```

Home Assistant, the Caséta bridge and AdGuard are found automatically:
`discover.py` matches them by hostname (`homeassistant…`, `lutron…`/
`caseta…`, `…adguard…`) and writes their MACs to `clients.auto.tfvars.json`.
If it can't find one, or finds several, it says so; then set `mac` in
`site.auto.tfvars`:

```hcl
haos = { zone = "iot", mac = "aa:bb:cc:dd:ee:ff" }
```

`mise run verify` fails if a fixed device is connected with a different
address (for example one with a fixed IP set on the device itself) or is
missing its name.

### mDNS reflector

`multicast_dns = true` on Trusted and IoT (set `homelab_mdns = true` to add
Homelab). The setting is sent when a network is created and not managed after
that, because some consoles keep mDNS on whatever the API sends (Guest and
Homelab come up with it on). `mise run verify` lists such networks as a
`note`, not a failure. To turn mDNS off, or on for a network that already
exists, do it in the UniFi app: *Settings → Networks*, either on the network
itself or under *Global Network Settings → Multicast DNS*, depending on the
console version.

### Guest

Guest is created as a normal ("corporate") network and pinned to the built-in
**Hotspot** zone, which is what keeps it internet-only. Zone-Based Firewall
consoles set a network's type from its zone, so the console shows it as a
guest network. Changing the type would recreate the network, so the repo
leaves it to the console.

## Moving devices

```sh
mise run devices:assign
```

It lists every connected device it hasn't asked about before (add `-- --all`
for every device), with its vendor, current network and whether it's wired,
and suggests a network: the reservations in this config first, then
[the rules above](#which-network-for-a-device) by name and vendor. Anything
unknown gets IoT. Press Enter to accept, or type `t`, `i`, `c`, `g`, `h`, `d`
(or `s` to skip). Your choices are saved in
`device_assignments.auto.tfvars.json` (gitignored, backed up with the site
files), and `mise run verify` checks them from then on.

Then it shows what it would change and asks first:

* **Wired devices** get their switch port's native network set. It skips
  uplinks, ports with several devices on them (another switch, or the Proxmox
  host: use `mise run proxmox:tags` for its guests), and the port your
  computer is on. Power-cycle a device if it doesn't get its new address
  within a minute.
* **Wi-Fi devices** can't be moved per device, so it tells you which Wi-Fi
  (or IoT key) to rejoin with. Some apps (eufy, for example) need the device
  removed and added again to change its Wi-Fi.

## Cameras key on the IoT Wi-Fi

`<SSID>-IoT` has two passwords (private pre-shared keys): the IoT password
(`TF_VAR_wifi_passphrase_iot`) puts a device on IoT, and the Cameras key
(`WIFI_PPSK_CAMERAS`) puts it on Cameras. OpenTofu doesn't manage these
keys, so a script sets them through the controller API. It also keeps the
SSID on 2.4 GHz only, because most smart devices are 2.4 GHz only and some
fail to join or keep dropping when the same SSID is on 5 GHz too:

```sh
mise run wifi:ppsk
```

It sends only what differs, keeps any other keys you added, and is safe to
rerun. Devices on `<SSID>-IoT` reconnect within a minute or so when the band
changes. If the console refuses, it says so: set it in the UniFi app under
*WiFi → <SSID>-IoT* instead (*Private Pre-Shared Keys*, *WiFi Band*).
OpenTofu ignores `<SSID>-IoT` after creating it, so it can never strip the
keys; that's why the band is set by this script and not by `mise run apply`.

## Changing a Wi-Fi password

Edit the secret in Bitwarden, then run `mise run plan` and `mise run apply`.
The exception is `<SSID>-IoT`: edit `TF_VAR_wifi_passphrase_iot` or
`WIFI_PPSK_CAMERAS` in Bitwarden, then run `mise run wifi:ppsk`.

For new random-word passwords for IoT, Guest and the Cameras key (devices on
them have to be given the new one), run these one at a time. The first
writes new values to Bitwarden without printing them, the next two apply the
Guest password, and the last sets the IoT password and Cameras key:

```sh
mise run secrets:rotate-wifi
```

```sh
mise run plan
```

```sh
mise run apply
```

```sh
mise run wifi:ppsk
```

The main Wi-Fi keeps its password unless you change
`TF_VAR_wifi_passphrase_trusted` yourself.

## Proxmox

Leave the Proxmox host's switch port on the default *Allow All* profile
(trunk). The host itself stays untagged on Default. Guests get a VLAN tag per
network (IoT `20`, Homelab `50`, and so on).

### Shared with proxmox-infra

The Proxmox server has its own repo, proxmox-infra. Each thing has one owner:

| Thing | Owner | The other repo |
|---|---|---|
| Networks, VLAN IDs, subnets, zone firewall, Wi-Fi, switch ports | unifi-infra | reads them (its `lan.yml` and docs/NETWORK.md follow) |
| DHCP reservations (fixed IPs) and local DNS names | unifi-infra | gives each guest a fixed MAC and uses DHCP inside it |
| Guests (create, size, disks, MACs), the node, `vmbr0`, the Proxmox firewall, Proxmox users and tokens | proxmox-infra | never changes them |
| VLAN tag of a guest proxmox-infra creates (Proxmox tag `tofu`) | proxmox-infra (`guest_vlans` in its `lan.yml`) | `proxmox:tags` only checks it |
| VLAN tag of any other guest | unifi-infra (`proxmox:tags`) | |
| AdGuard Home's config | proxmox-infra (`AdGuardHome.yaml`) | `adguard:local-dns` adds rules that file already has |

So to move a proxmox-infra guest to another network, change `guest_vlans` in
proxmox-infra and apply it there; choose the same network here in
`mise run devices:assign` so `verify` agrees.

One-time: create an API token in the Proxmox web UI under *Datacenter →
Permissions → API Tokens → Add*, user `root@pam`, token ID `unifi-infra`,
untick *Privilege Separation* (so it can change guests' network cards), and
copy the secret (it's shown only once). Then save it in Bitwarden; this asks
for the URL (e.g. `https://<proxmox-host>:8006`), the token ID and the
secret:

```sh
mise run secrets:proxmox
```

After creating or moving guests:

```sh
mise run proxmox:tags
```

Each guest NIC is matched by MAC to the network you picked in
`mise run devices:assign`, or to its reservation here (Home Assistant → IoT,
AdGuard → Homelab). Guests with neither, and no VLAN tag yet, go on
**Homelab**, so a new VM doesn't sit on Default next to your UniFi gear.

* Guests with the Proxmox tag `tofu` belong to proxmox-infra, which sets
  their VLAN tag. `proxmox:tags` never changes them. If the network you chose
  for one here differs from its tag, it prints a `CONFLICT` line, changes
  nothing for that guest and exits with an error: change it on one side (see
  [Shared with proxmox-infra](#shared-with-proxmox-infra)).
* To keep a guest on Default, choose Default for it in `mise run devices:assign`.
* A tag you set by hand on an unassigned guest is left alone, and
  `mise run proxmox:tags -- --default-network none` skips unassigned guests.
* A container with a fixed IP (set in Proxmox under *Network*) would keep it
  on the new network, so `proxmox:tags` switches it to DHCP, which hands out
  its reservation. A VM's fixed IP lives inside the VM, so change it there.
* `mise run verify` fails for any Proxmox guest on Default that you didn't
  choose Default for.

It shows the changes and asks first, sets the tags, then offers to reboot the
changed guests so they get an address on the new network. Rerunning it is
safe. It never changes the host: if `vmbr0` isn't VLAN-aware, it skips the
guests that need a tag and says so. Making the bridge VLAN-aware is
proxmox-infra's job (its docs/NETWORK.md).

## AdGuard Home (DNS)

AdGuard Home runs on Homelab with a fixed IP, 192.168.50.53 (`adguard.ip` to
change). Every managed network's DHCP hands it out as the first DNS server,
with the network's own gateway (e.g. 192.168.20.1 on IoT) as the second, and
IoT, Cameras and Guest may reach it on port 53 and nothing else on Homelab.

* `discover.py` finds it by a hostname containing "adguard". If yours
  doesn't, set `adguard = { mac = "aa:bb:cc:…" }` in `site.auto.tfvars`.
* Default (Mgmt) is imported read-only, so its DHCP keeps the gateway as DNS;
  set it in the UniFi app if you want AdGuard there too.
* The gateway is there so names still resolve when AdGuard is down. Devices
  don't strictly try the first server first, though: some spread queries over
  both, or switch after one slow answer, so part of their lookups skip
  AdGuard's blocking even while it's up. To hand out AdGuard only (no
  internet name lookups while it's down), set
  `adguard = { mac = "…", fallback_dns = false }`. To go back to the gateway
  alone, set `adguard = { mac = "…", dhcp_dns = false }`.
* If a device can't reach a cloud service, check AdGuard's *Query Log* for a
  blocked domain before suspecting the firewall.

**Is anything bypassing AdGuard?** This lists the devices connected right
now that sent AdGuard few or no queries in its stats window (24 hours by
default). It only reads from AdGuard and the controller. It needs AdGuard's
URL and web UI login in Secrets Manager. Copy them there once from your
personal Bitwarden vault:

```sh
mise run secrets:adguard
```

It looks for vault logins matching "adguard" (and asks which one if there
are several), unlocking the vault with `bw` like `secrets:escrow` does, and
takes the username, password and the item's URL. If nothing matches, or the
item has no URL, it asks for what's missing. Use
`mise run secrets:adguard -- --search "<name>"` for an item with another
name, or `-- --manual` to type everything. Rerun it after you change the
AdGuard password. Then:

```sh
mise run dns:check
```

Add `-- --all` to see the query count for every device. A device on the list
is probably using the gateway (the second DNS server), a hard-coded public
DNS server (Chromecasts and some TVs use 8.8.8.8), or DNS over HTTPS, or it's
simply quiet. AdGuard can't see queries that skip it, so this points at
devices rather than proving where their queries went. Restart a listed device
so it picks up DNS from DHCP again; if it still doesn't show up, it ignores
DHCP's DNS.

## How existing config is protected

* **Everything else on the controller is imported read-only.**
  `scripts/discover.py` reads the controller (GET only). Objects that match
  this config (a network with the same name or VLAN, the same SSID name,
  custom zone name, or a `tofu:` policy) are adopted into the managed
  resources by ID (`discovered.auto.tfvars.json`, used by `imports.tf`).
  Everything else (the Default network, other SSIDs, zones and policies) goes
  into `existing_imports.tf`, and `protect_generated.py` adds
  `prevent_destroy = true` and `ignore_changes = all` to each one, removes its
  secrets, and removes the empty attributes the provider would reject.
* WAN and VPN networks and the built-in zones are never managed. Built-in
  zones are only looked up by name.
* **Every network, zone and SSID has `prevent_destroy`**, so a plan that would
  delete or replace one fails instead of running.
* **State is encrypted** (OpenTofu native AES-GCM, passphrase from Bitwarden),
  because imported Wi-Fi passwords end up in it.

### Rebuilding the state

`mise run apply` backs up the encrypted state to Drive, and `./bootstrap.sh`
restores it on a machine that has none, so you shouldn't need this. If the
state is lost and Drive has no copy either, the config can adopt everything
again: the import blocks in `imports.tf` and `existing_imports.tf` bring each
object back by its controller ID. Move the old state and site files aside,
then run:

```sh
./bootstrap.sh
```

The plan should show only imports (**N to import, 0 to add, 0 to change, 0 to
destroy**). Apply it with `mise run apply`.

### Switching provider

Until December 2026 this repo used the `filipowm/unifi` provider. The two
providers can't read each other's state, so moving to `ubiquiti-community/unifi`
rebuilds the state once: it forgets every object (in OpenTofu only, nothing
on the console changes) and imports it again under the new provider. It happens once,
on the machine that holds the state, as part of the usual:

```sh
git pull && ./bootstrap.sh
```

`bootstrap.sh` sees that the state still uses the old provider and runs
`mise run provider:switch`. That takes a snapshot of the console, keeps a copy
of the state and of `existing.generated.tf` (as `*.pre-provider-switch`),
forgets everything, reruns discovery, regenerates the read-only config and
shows the plan. It never applies. Rerunning it is safe.

The plan should show **about 63 to import, 0 to add, 6 to change, 0 to
destroy** (more changes if you have more fixed clients). The changes are
expected and harmless:

* the two SSIDs managed here (`unifi_wlan.this`): `passphrase`. An import
  can't read the Wi-Fi password back, so the one from Bitwarden is sent once.
  It's the same password, so devices stay connected, though the access points
  may take a few seconds to reapply the SSID.
* every fixed client (`unifi_client.reservation`): `skip_forget_on_destroy`
  false → true, which only tells OpenTofu never to forget the device's history.

Anything else (an add, a destroy, a change to a network, zone, policy or
`existing_*`) means stop. Otherwise:

```sh
mise run apply -- "provider switch"
```

```sh
mise run verify
```

`mise run ips` is gone: IPS is now part of the plan (see
[Intrusion prevention](#intrusion-prevention)). The policy order entries are
gone too, because the new provider can't manage order; the console keeps the
order it has, and `verify` checks it.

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
   (OpenTofu, the `bws` and `bw` Bitwarden CLIs, rclone, tflint, Python),
   bws-kit and drive-backup are pinned in `scripts/tools.sh`, and bootstrap
   installs [mise](https://mise.jdx.dev) if you don't have it.

On a first run the plan creates the networks, zones, policies, SSIDs and
reservations that don't exist yet, and adopts the ones that do. Apply it, run
`mise run wifi:ppsk`, then move devices with `mise run devices:assign` and
`mise run proxmox:tags`.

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

### Replacing the Bitwarden access token

If every live task fails with `[400 Bad Request] {"error":"invalid_client"}`,
the saved access token has expired or been revoked. In the Bitwarden Secrets
Manager web app, open the machine account (*Machine accounts → unifi-infra →
Access tokens*), create a new token, then run this and paste it when asked
(it isn't shown or kept in your shell history):

```sh
mise run secrets:token
```

It replaces the saved token and checks that Bitwarden accepts it.

If tasks still fail with `invalid_client` after that, an old token is exported
in your shell and wins over the saved one (`secrets:token` warns about this).
Remove the `BWS_ACCESS_TOKEN` line from your shell startup file (e.g.
`~/.zshrc`), then run this in the same terminal:

```sh
unset BWS_ACCESS_TOKEN
```

`mise run secrets:setup` (`scripts/secrets_setup.py`) is **idempotent**. It
creates only secrets that don't exist yet and never overwrites or rotates one,
so you can rerun it anytime (`mise run secrets:setup -- --dry-run` shows what
it would do).

| Secret key | How it gets its value |
|---|---|
| `UNIFI_API` | asks (default `https://192.168.1.1`) |
| `UNIFI_API_KEY` **or** `UNIFI_USERNAME` + `UNIFI_PASSWORD` | asks which method you use, then for the key or the local admin login (hidden input) |
| `UNIFI_INSECURE` | asks (default `true`, for the console's self-signed cert) |
| `TF_VAR_ssid_base` | asks for the main SSID name (kept out of git) |
| `TF_VAR_wifi_passphrase_trusted` | asks for the **current** `<SSID>` password so devices stay connected, or press Enter to generate one |
| `TF_VAR_state_passphrase` | generated (encrypts state, **don't lose it**) |
| `TF_VAR_wifi_passphrase_iot`, `TF_VAR_wifi_passphrase_guest`, `WIFI_PPSK_CAMERAS` | generated: 4 random words from the [EFF word list](https://www.eff.org/dice), e.g. `word-word-word-word` (about 52 bits) |
| `PROXMOX_*` | `mise run secrets:proxmox` (see [Proxmox](#proxmox)) |
| `ADGUARD_URL`, `ADGUARD_USERNAME`, `ADGUARD_PASSWORD` | `mise run secrets:adguard` copies them from your personal vault (see [AdGuard Home](#adguard-home-dns)) |

The Drive backup's keys and Google sign-in are not in this project: they're
in drive-backup's own project (see
[Off-site backups](#off-site-backups-encrypted-google-drive)).

### Recovery keys

`TF_VAR_state_passphrase` is the only way to read the encrypted state, so
keep a second copy in your **personal** Bitwarden vault:

```sh
mise run secrets:escrow
```

It reads the key from Secrets Manager and writes it, as a hidden
field, to one secure note called `unifi-infra recovery keys`, using the pinned
Bitwarden CLI (`bw`). If `bw` isn't logged in or is locked, it asks for your
email, master password and 2FA in the terminal. The master password and
session key are never saved, and the values are never printed. Rerunning it
creates the note, updates it if a key changed, or leaves it alone.
`secrets:setup` (and so `bootstrap.sh`) offers to run it until it has. For a
self-hosted or EU vault, run `bw config server <url>` once first.
If `bw` says *Please update your app*, the pinned version is too old for
Bitwarden's servers: run `git pull && ./bootstrap.sh` to install the version
now pinned in `mise.toml`, then `mise run secrets:escrow`.

## Keeping the repo safe to publish

The repo is written so it could be made public without exposing your network:

* **In git:** only generic code and the network *plan* (VLAN numbers, subnet
  scheme, firewall intent). No SSID name, MAC addresses, device names,
  controller IDs, passwords or tokens.
* **In Bitwarden:** every secret, plus the SSID name (`TF_VAR_ssid_base`).
* **Gitignored, backed up encrypted to Drive:** the site files discovery
  generates (`existing_imports.tf`, `existing.generated.tf`, `*.auto.tfvars.json`),
  your own overrides in `site.auto.tfvars` (MACs and so on), and the OpenTofu
  state (already encrypted). `mise run apply` backs them up automatically;
  `mise run site:backup` and `mise run site:restore` do it by hand.
* **Enforced:** `mise run check:public` (part of CI) fails if a site file, a
  real MAC address or a literal secret is ever tracked. CI runs with read-only
  permissions, no secrets, and actions pinned to exact commits.

Put per-device settings in `site.auto.tfvars`, not `terraform.tfvars`.

### Provider checksums

`.terraform.lock.hcl` is committed. It holds the UniFi provider's checksums
for every platform, from the provider's signed release, so your machine and CI
refuse a provider download that doesn't match. `tofu init` (run by
`bootstrap.sh`) writes it. Commit it the first time, and again whenever you
change the provider version in `versions.tf`:

```sh
git add .terraform.lock.hcl && git commit -m "Update provider checksums"
```

If `bootstrap.sh` says the file changed and you didn't change the provider,
look at `git diff .terraform.lock.hcl` first. New `h1:` lines only mean
`tofu init` added this machine's own checksum, which is fine to commit. A
changed or removed line is not: don't commit it until you know why.

## Snapshots and restore

`mise run apply` always runs `scripts/snapshot.py` first. If the snapshot
fails, the apply doesn't run. Each snapshot goes in
`snapshots/<UTC timestamp>-<description>/` (gitignored, because it contains
Wi-Fi passwords). The description is your note, if you give one, or else what
the saved plan changes:

| Command | Snapshot name |
|---|---|
| `mise run apply` | `20261204T190312Z-apply-2add-1chg` |
| `mise run apply -- "Apple TV to Trusted"` | `20261204T190312Z-apple-tv-to-trusted` |
| `mise run snapshot -- --note "before firmware"` | `20261204T190312Z-before-firmware` (no apply) |

Each snapshot holds:

* `note.txt`: the full note, the git commit, and every resource the plan
  adds, changes, replaces or destroys.
* `controller.unf`: a full UniFi Network backup made through the controller
  API. If your API key or admin account isn't allowed to make backups, the
  script stops and tells you to download one from the UniFi app into that
  folder, then rerun with `mise run snapshot -- --allow-no-unf`.
* JSON dumps of networks, WLANs, firewall zones and policies, port profiles,
  device port overrides, DHCP reservations and site settings. These are handy
  for diffing before and after (`diff -r snapshots/A snapshots/B`).

Snapshots hold Wi-Fi passwords in plain text, so only the newest 5 are kept on
your machine. After each snapshot, older ones are deleted, but only once their
encrypted copy is on Drive (see [Off-site backups](#off-site-backups-encrypted-google-drive)).
One that isn't on Drive stays, and the snapshot says so. To keep a different
number, change `UNIFI_SNAPSHOT_KEEP` in `mise.toml` (0 keeps everything). To
get an older one back, use `mise run backup:restore`.

**To restore:** in the UniFi app, go to *Settings → Control Plane → Backups*
(on older versions, *Settings → System → Backups*). Choose *Restore*, then
upload `controller.unf`. The console restarts the Network application with the
old config. Then bring OpenTofu's state in line with what's on the controller
now, and see what tofu would re-apply:

```sh
./bin/tf apply -refresh-only
```

```sh
mise run plan
```

### Off-site backups (encrypted, Google Drive)

Each snapshot is also uploaded to Google Drive with
[drive-backup](https://github.com/philng/drive-backup), a small shared tool
around rclone. Contents are encrypted on your machine before upload (rclone
crypt), so Drive only ever stores ciphertext. File names stay readable (each
snapshot's timestamp and description, with `.bin` added), so you can tell them
apart in Drive. Don't put secrets in a note. If Drive isn't set up or is
unreachable, the upload prints a warning and the apply still runs, because the
local snapshot already exists.

**Where:** the Drive folder `Backups/unifi-infra` (`DRIVE_BACKUP_FOLDER` in
`mise.toml`), which holds one encrypted archive per snapshot
(`<timestamp>-<description>.tar.gz`) plus `site/` for the site files and
state (`site/<timestamp>.tar.gz` and `site/latest.tar.gz`). Each backup is a
single file because Drive is slow per file, not per byte. To use another
folder, change `DRIVE_BACKUP_FOLDER`, then move what's already there (on
Drive's side, nothing is downloaded or decrypted):

```sh
mise run backup:move -- Backups/unifi-infra
```

The Google sign-in only covers files drive-backup created (scope
`drive.file`). So if you already have your own `Backups` folder, it can't see
it, and Drive shows a second `Backups` folder next to it. That's harmless.

**Keys and sign-in:** the encryption password and salt
(`DRIVE_BACKUP_PASSWORD`, `DRIVE_BACKUP_SALT`) and the Google sign-in
(`RCLONE_CONFIG_GDRIVE_TOKEN`, plus `RCLONE_CONFIG_GDRIVE_CLIENT_ID` and
`_CLIENT_SECRET` if you use your own Google app) live in a separate Bitwarden
Secrets Manager project, `drive-backup`, shared with your other machines that
back up to Drive. This repo's machine account needs **read & write** access to
it. drive-backup reads them with the same access token as the rest of this
repo (bws-kit, `BWS_KIT_SERVICE` in `mise.toml`).

**Setup:** `./bootstrap.sh` runs it, or by hand:

```sh
mise run backup:setup
```

It creates the `drive-backup` project if this machine account can (otherwise
create it in the Secrets Manager web app and give the machine account
**read & write**), and only adds what's missing. The first time, it copies
the sign-in and keys this repo used before (`UNIFI_BACKUP_PASSWORD`,
`UNIFI_BACKUP_SALT` and `RCLONE_CONFIG_GDRIVE_*` from this repo's project),
so the backups already on Drive stay readable. On a new setup it generates the
keys and opens a browser for the Google sign-in. It then offers to copy the
keys into your personal vault as a secure note (`drive-backup recovery keys`),
because without them the backups can't be read. Once `mise run backup:check`
passes, the old `UNIFI_BACKUP_*` and `RCLONE_CONFIG_*` secrets in this repo's
project are leftovers that nothing uses. Delete them with:

```sh
mise run backup:cleanup
```

It runs the check again, makes sure the `drive-backup` project has the same
encryption password and salt (so every backup on Drive stays readable), lists
the names and asks before deleting. Values are never printed.

To check it, or to find out why it doesn't work:

```sh
mise run backup:check
```

It lists which secrets are set (names only), tests the Google sign-in while
creating the backup folder on Drive if it's missing, then writes a small
encrypted file (`.backup-check`, overwritten each time) and reads it back. On
failure it prints rclone's own error and what to do.

**If it says `invalid_grant`,** the Google sign-in has expired or been
revoked. Sign in again (opens a browser), then check:

```sh
mise run secrets:drive-signin
```

```sh
mise run backup:check
```

A sign-in with your own Google app expires after 7 days while the app's
*Publishing status* is *Testing*. Publish it (step 1.3 below) so it doesn't.

**Nothing waits forever:** each upload or download stops after 5 minutes
(`DRIVE_BACKUP_TIMEOUT` in `mise.toml`), stalled connections give up after a
minute, and long transfers print a progress line every 15 seconds. The site
backup at the end of `mise run apply` runs after the apply has finished and
the state is saved, so if it fails or you press Ctrl-C there, your network and
local state are fine: rerun just that step with `mise run site:backup` (and
`mise run backup:check` if it keeps failing).

**If Drive is slow:** each call takes a few seconds on its own, mostly because
every call refreshes the sign-in and Google throttles rclone's shared,
built-in app. For the biggest speed-up, use your own Google app (optional,
free):

1. In the [Google Cloud console](https://console.cloud.google.com/):
   1. **Create a project:** project picker at the top → *New project* → any
      name (e.g. `homelab-backup`) → *Create*, then select it.
   2. **Enable the Drive API:** *APIs & Services → Library* → search
      **Google Drive API** → *Enable*.
   3. **Set up the OAuth consent screen:** *APIs & Services → OAuth consent
      screen* (it opens *Google Auth Platform*) → *Get started*:
      * *App information:* any app name (e.g. `homelab-backup`) and your
        email as the support email → *Next*.
      * *Audience:* **External** → *Next*.
      * *Contact information:* your email → *Next*.
      * Agree to the policy → *Continue* → *Create*.
      * *Branding:* if it asks for a privacy policy link, use
        `https://github.com/philng/drive-backup/blob/main/PRIVACY.md`.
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
   browser), and saves the client ID, secret and a new sign-in in the
   `drive-backup` project (a sign-in only works with the app that made it).
   Nothing is saved if you cancel the sign-in. Rerun it any time to change
   the client.
3. Run `mise run backup:check`.

**Older backups become invisible when you switch apps.** The `drive.file`
scope only covers files made by the *same* app, so backups uploaded with
rclone's built-in app stay in your Drive, but drive-backup can no longer list
or restore them. The first backup with your app creates a fresh
`Backups/unifi-infra` folder next to the old one. If you need something from
the old one, restore it before switching. Otherwise you can delete the old
folder in Drive once a new backup exists.

**To restore from Drive,** list what's there, then download one snapshot by
its timestamp. It's decrypted into `snapshots/<timestamp>-<description>/` and
its `note.txt` is printed:

```sh
mise run backup:list
```

```sh
mise run backup:restore -- 20261204T002441Z
```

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

**On every PR** (GitHub Actions, `.github/workflows/ci.yml`; docs-only PRs are
skipped, and nothing reruns on merge), using the same pinned tools through
`mise run check`:

* `tofu fmt -check`: formatting
* `tflint`: lint, with the Terraform recommended ruleset
* `tofu validate`: syntax and types
* `tofu test`: offline plan tests against a mocked UniFi provider. They cover
  the network plan (VLANs, subnets, mDNS, Guest in Hotspot, Homelab isolation
  policies and their order, SSIDs, IPS), Home Assistant on Homelab with the Caséta
  bridge on IoT, fixed IPs from discovered MACs,
  subnets following `lan_prefix`, fixed addresses and names (including
  clashes and out-of-range hosts), AdGuard DNS with and without the
  gateway fallback, and the gateway lockdown.
* Python unit tests (`tests/test_*.py`) for the scripts: device suggestions,
  switch-port and Proxmox moves, snapshots and their pruning, the PPSK keys, the Drive sign-in,
  the recovery-key note and the generated-config hardening.

Run the same checks locally with `mise run check`.

**What CI can't cover:** CI can't reach your controller. It can't prove the
controller accepts a change or that devices behave as expected afterwards.
That's what the live loop is for: `plan` shows exactly what would change,
`apply` takes a snapshot first, and `verify` (`scripts/verify.py`, read-only)
confirms on the real controller that each network has the right VLAN, subnet
and mDNS, each zone has its network, every `tofu:` policy is present and
enabled, the console blocks the "blocked by default" zone pairs, each SSID is on the right network, the reservations have the right
fixed IPs, assigned devices are on their network, and no Proxmox guest is left
on Default.

## Layout

| File | Purpose |
|---|---|
| `versions.tf` | provider pin, state encryption |
| `providers.tf` | provider (credentials from env via `bws run`) |
| `variables.tf`, `terraform.tfvars` | settings (generic only) |
| `site.auto.tfvars` | your device-specific overrides (gitignored) |
| `networks.tf`, `zones.tf`, `policies.tf`, `wlans.tf`, `clients.tf` | the network plan |
| `security.tf` | intrusion prevention (IPS) settings |
| `imports.tf` | adopts existing objects that match the plan |
| `existing_imports.tf`, `existing.generated.tf` | generated: everything else, read-only (gitignored) |
| `outputs.tf` | addresses, IDs, and what `verify` expects |
| `scripts/discover.py` | read-only controller inventory, writes the import files |
| `scripts/protect_generated.py` | adds `prevent_destroy`/`ignore_changes`, removes secrets and empty attributes |
| `scripts/assign_devices.py` | suggests and applies a network for each connected device (`mise run devices:assign`) |
| `scripts/move_ports.py` | switch-port helpers shared by `devices:assign`, `proxmox:tags` and `verify` |
| `scripts/proxmox_tags.py` | sets Proxmox guests' VLAN tags (`mise run proxmox:tags`) |
| `scripts/proxmox_secret.py` | saves the Proxmox API token in Bitwarden (`mise run secrets:proxmox`) |
| `scripts/dns_check.py` | lists devices that may be bypassing AdGuard (`mise run dns:check`) |
| `scripts/fixed_add.py` | writes a device's `fixed_clients` line from the controller (`mise run fixed:add`) |
| `scripts/adguard_local_dns.py` | makes AdGuard forward `home.arpa` and short names to the gateway (`mise run adguard:local-dns`) |
| `scripts/adguard_secret.py` | copies the AdGuard login from your vault into Secrets Manager (`mise run secrets:adguard`) |
| `scripts/wlan_ppsk.py` | puts the Cameras key on the IoT SSID (`mise run wifi:ppsk`) |
| `scripts/verify.py` | read-only check against the controller (`mise run verify`) |
| `scripts/apply.sh` | snapshot, apply the saved plan, back up site files (`mise run apply`) |
| `scripts/provider_switch.sh` | one-time move of the state to the new provider (`mise run provider:switch`) |
| `scripts/snapshot.py` | pre-apply `.unf` backup and JSON dump, uploaded encrypted to Drive |
| `scripts/site_sync.sh` | backs up / restores gitignored site files and state to Drive |
| `scripts/drive_setup.sh` | sets up and checks the Drive backup with drive-backup (`mise run backup:setup`, `backup:check`) |
| `scripts/drive_cleanup.py` | deletes the old Drive secrets after the move to drive-backup (`mise run backup:cleanup`) |
| `scripts/tools.sh` | installs the pinned bws-kit and drive-backup into `.tools/` (`mise run tools`) |
| `scripts/backup_restore.sh` | downloads and decrypts one snapshot (`mise run backup:restore`) |
| `scripts/secrets_setup.py` | creates missing Bitwarden secrets (`mise run secrets:setup`) |
| `scripts/secrets_escrow.py` | copies the recovery keys to your personal vault (`mise run secrets:escrow`) |
| `scripts/unifi_api.py` | shared API client (API key or local admin login) |
| `scripts/check_public_safe.py` | CI guard: nothing network-identifying or secret in git |
| `bootstrap.sh` | one-command, resumable setup (see Quick start) |
| `bin/tf`, `bin/tf-env` | run `tofu` or any command with Bitwarden secrets injected |
| `bin/bws-creds` | loads the saved Bitwarden token and project ID (keychain or 600 file) |
| `mise.toml` | pinned tools and tasks |
| `.github/workflows/ci.yml`, `.tflint.hcl` | CI checks |
