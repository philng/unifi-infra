# unifi-infra

The home UniFi network (UCG Fiber) as code, using OpenTofu and the community
[`filipowm/unifi`](https://search.opentofu.org/provider/filipowm/unifi/latest)
provider (v1.1, which supports Zone-Based Firewall). Secrets come from
Bitwarden Secrets Manager and are never written to disk or to git.

## What it builds

| Network | VLAN | Subnet | Zone | mDNS | Notes |
|---|---|---|---|---|---|
| Default (Mgmt) | 1 | your current LAN, e.g. 192.168.1.0/24 | Internal (built-in) | | Existing. Imported read-only, UniFi gear only |
| Trusted | 10 | 192.168.10.0/24 | Trusted | on | Phones, laptops |
| IoT | 20 | 192.168.20.0/24 | IoT | on | Smart devices, Home Assistant .10, Caséta bridge .11 |
| Cameras | 30 | 192.168.30.0/24 | Cameras | | HomeBase (wired), doorbell |
| Guest | 40 | 192.168.40.0/24 | Hotspot (built-in) | | Internet only, client isolation |
| Homelab | 50 | 192.168.50.0/24 | Homelab | | Proxmox guests |

**Addressing follows your current gateway.** New networks are
`<lan_prefix>.<VLAN>.0/24`, so the third octet always equals the VLAN. With a
192.168.1.1 gateway that gives the subnets above. `discover.py` reads
`lan_prefix` from your existing Default network. A network that already exists
on the controller keeps its current subnet, and the Home Assistant/Caséta
addresses follow the IoT subnet (.10 and .11). The table shows the result for
a 192.168.1.x LAN. Run `./bin/tf output addresses` to see the actual values.

**SSIDs:** `MyRouterFast` → Trusted (WPA2/WPA3, visible), `MyRouterFast-IoT` →
IoT (WPA2, plus a Cameras PPSK you add in the UI), `MyRouterFast-Guest` → Guest.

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

**Fixed IPs:** Home Assistant (192.168.20.10) and the Caséta bridge (192.168.20.11)
get DHCP reservations keyed by MAC, so their addresses never change and the
policies above stay correct. You don't need to look up the MACs:
`discover.py` finds both clients by hostname (`homeassistant…`, `lutron…`/
`caseta…`) and writes them to `clients.auto.tfvars.json`. If it can't find one
(or finds several), it says so; then set `mac` in `terraform.tfvars`.

"Block new connections" matches only `NEW`/`INVALID` states, so replies to
connections opened from the other side still get through.

**mDNS reflector:** `multicast_dns = true` on Trusted and IoT (set
`homelab_mdns = true` to add Homelab).

## How existing config is protected

* **Everything already on the controller is imported first** (stage 0), before
  anything is created. `scripts/discover.py` reads the controller (GET only).
  * Objects that match this config (same VLAN, SSID name, custom zone name or a
    `tofu:` policy) are **adopted** into the managed resources instead of being
    duplicated. Their IDs go into `discovered.auto.tfvars.json` and
    `imports.tf` imports each one at the stage that manages it.
  * Everything else (the Default network, other SSIDs, custom zones and
    policies) is imported **read-only**. `protect_generated.py` adds
    `prevent_destroy = true` and `ignore_changes = all` to each one and
    redacts its secrets.
  * WAN and VPN networks and the built-in zones are never managed. Built-in
    zones are only looked up by name.
* **Every network, zone, SSID and device resource has `prevent_destroy`**, so a
  plan that would delete or replace one fails instead of running.
* **Staged rollout** (`stage` in `terraform.tfvars`) follows the build order,
  so each apply changes one layer.
* **State is encrypted** (OpenTofu native AES-GCM, passphrase from Bitwarden),
  because imported Wi-Fi passwords end up in it.
* The HomeBase switch's other port overrides are copied from the controller
  into `switch_ports.auto.tfvars.json`, so managing the HomeBase port can't wipe
  the switch's other ports.

## One-time setup

1. **UniFi:** Network 9.0.108 or later with Zone-Based Firewall migrated. Create
   an API key under *Settings → Control Plane → Integrations*.
2. **Bitwarden Secrets Manager:** create a project (e.g. `unifi-infra`) and a
   machine account with read access to it. Add these secrets. The **key** is
   the environment variable name, because `bws run` injects each secret under
   its key.

   | Secret key | Value |
   |---|---|
   | `UNIFI_API` | `https://192.168.1.1` (console address, no `/api`) |
   | `UNIFI_API_KEY` | the API key from step 1 |
   | `UNIFI_INSECURE` | `true` if the console uses its self-signed certificate |
   | `TF_VAR_state_passphrase` | long random string (encrypts state, **don't lose it**) |
   | `TF_VAR_wifi_passphrase_trusted` | `MyRouterFast` password. Use the **current** one to avoid reconnecting every device |
   | `TF_VAR_wifi_passphrase_iot` | `MyRouterFast-IoT` password (used when the SSID is created) |
   | `TF_VAR_wifi_passphrase_guest` | `MyRouterFast-Guest` password |
   | `WIFI_PPSK_CAMERAS` | Cameras key for `MyRouterFast-IoT`. Kept here for safekeeping, entered in the UI by hand |

3. **Workstation:** install `tofu` (1.8 or later), [`bws`](https://bitwarden.com/help/secrets-manager-cli/)
   and `python3`. Then:
   ```sh
   export BWS_ACCESS_TOKEN=...   # machine account token (keep it in your keychain/1Password, not in a file)
   export BWS_PROJECT_ID=...
   ./bin/tf init
   ```

**Changing a Wi-Fi password:** edit the secret in Bitwarden, then run
`./bin/tf plan` and `./bin/tf apply`. The exception is `MyRouterFast-IoT`.
Change its password in the UniFi UI, because tofu ignores that SSID after
creation so it can never strip the PPSK key (the provider has no PPSK support).

## Rollout

Run `./bin/tf plan` first every time and read it. **Stop if a plan shows
`destroy`, `must be replaced`, or any change to an `existing_*` resource.**
Nothing here applies itself.

### Stage 0: import existing config (no changes to the network)

```sh
./bin/tf-env python3 scripts/discover.py --homebase-switch-mac <switch-mac>   # MAC optional
less discovery/summary.txt                       # inventory with IDs (gitignored)
./bin/tf plan -generate-config-out=existing.generated.tf
python3 scripts/protect_generated.py existing.generated.tf
./bin/tf plan     # expect: N to import, 0 to add, 0 to change, 0 to destroy
./bin/tf apply
git add existing_imports.tf existing.generated.tf discovered.auto.tfvars.json clients.auto.tfvars.json switch_ports.auto.tfvars.json
```

The first `plan -generate-config-out` may print errors about the generated
file. That's expected: the file is still written. Run the protect script, then
plan again. Check that `existing.generated.tf` contains `REDACTED` and no
plaintext passwords before committing.

### Stage 1: networks

Set `stage = 1`. Expect 5 networks to add (or update, for VLANs that already
exist). Nothing is on them yet, so nothing drops.

### Stage 2: zones and firewall

Set `stage = 2`. Expect 4 custom zones and the `tofu:` policies. Afterwards,
check the zone matrix in *Settings → Security → Zone Matrix*. Make sure Guest
shows up in the Hotspot zone.

### Stage 3: SSIDs and DHCP reservations

Check that `clients.auto.tfvars.json` has MACs for `haos` and `lutron`
(from discover), then set `stage = 3`. If `MyRouterFast` already exists it is adopted. The plan will show
it moving to the Trusted network, so its clients reconnect and get 192.168.10.x
addresses. Then:

1. Add the Cameras PPSK in the UI: *WiFi → MyRouterFast-IoT → Private
   Pre-Shared Keys*, using `WIFI_PPSK_CAMERAS` from Bitwarden, on network
   Cameras.
2. Move devices over a few at a time, starting with Home Assistant (it gets
   192.168.20.10 from its reservation) and the Caséta bridge (192.168.20.11). Once
   they're on IoT, reboot each one (or renew its lease) so it picks up the
   fixed address. `homeassistant.local` keeps working, since mDNS is on.

### Stage 4: HomeBase port

Set `homebase_port.switch_mac` and `port_number`. Run discover again with
`--homebase-switch-mac` so the switch's current port overrides are captured,
then set `stage = 4`. The plan should show **only** the HomeBase port changing.
After applying, restart the HomeBase. The jack must run directly to a UniFi
switch or UCG Fiber port, with no unmanaged switch in between.

### Proxmox

Leave the Proxmox host's switch port on the default *Allow All* profile (trunk).
Make `vmbr0` VLAN-aware and give guests VLAN tag `50`.

## Testing

`tofu test` runs offline against a mocked provider and checks the plan for
each stage (no controller or secrets needed):

```sh
tofu init -backend=false && tofu test
```

## Layout

| File | Purpose |
|---|---|
| `versions.tf` | provider pin, state encryption |
| `providers.tf` | provider (credentials from env via `bws run`) |
| `variables.tf`, `terraform.tfvars` | settings and rollout stage |
| `networks.tf`, `zones.tf`, `policies.tf`, `wlans.tf`, `clients.tf`, `devices.tf` | the network plan |
| `imports.tf` | adopts existing objects that match the plan |
| `existing_imports.tf`, `existing.generated.tf` | generated at stage 0: everything else, read-only |
| `scripts/discover.py` | read-only controller inventory, writes the import files |
| `scripts/protect_generated.py` | adds `prevent_destroy`/`ignore_changes` and redacts secrets |
| `bin/tf`, `bin/tf-env` | run `tofu` or any command with Bitwarden secrets injected |
