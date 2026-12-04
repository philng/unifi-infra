# ---------------------------------------------------------------------------
# Secrets: injected by `bws run` as TF_VAR_* environment variables.
# Never put values for these in a .tfvars file.
# ---------------------------------------------------------------------------
variable "state_passphrase" {
  description = "Passphrase that encrypts local state and plan files (BWS key: TF_VAR_state_passphrase). Min 16 chars."
  type        = string
  sensitive   = true
}

# One Bitwarden secret per Wi-Fi password. To rotate: edit the secret in
# Bitwarden, then run `./bin/tf apply`.
variable "wifi_passphrase_trusted" {
  description = "Passphrase for the Trusted SSID (BWS key: TF_VAR_wifi_passphrase_trusted)."
  type        = string
  sensitive   = true
}

variable "wifi_passphrase_iot" {
  description = "Initial passphrase for the IoT SSID (BWS key: TF_VAR_wifi_passphrase_iot). Only used at creation, see wlans.tf."
  type        = string
  sensitive   = true
}

variable "wifi_passphrase_guest" {
  description = "Passphrase for the Guest SSID (BWS key: TF_VAR_wifi_passphrase_guest)."
  type        = string
  sensitive   = true
}

variable "ssid_base" {
  description = "Main SSID name; the others are <base>-IoT and <base>-Guest. From Bitwarden (TF_VAR_ssid_base) so it stays out of git."
  type        = string
}

# ---------------------------------------------------------------------------
# Rollout stage, following the plan's build order so nothing drops at once:
#   0  import existing config only (read-only, protected); create nothing
#   1  create networks (VLANs) - no clients on them yet, safe. Networks that
#      already exist are adopted with their current subnet.
#   2  renumber adopted networks to <lan_prefix>.<VLAN>.0/24 - devices on them
#      get new addresses (README: Stage 2)
#   3  zones + firewall policies
#   4  SSIDs + DHCP reservations (HA and Caseta bridge) - devices start moving
#   5  HomeBase switch port -> Cameras native VLAN (then restart the HomeBase)
# ---------------------------------------------------------------------------
variable "stage" {
  description = "Rollout stage 0-5, see comment above. Raise one step at a time."
  type        = number
  default     = 0
  validation {
    condition     = contains([0, 1, 2, 3, 4, 5], var.stage)
    error_message = "stage must be 0, 1, 2, 3, 4 or 5."
  }
}

variable "discovered" {
  description = "IDs of objects that already exist on the controller and match this config. Written by scripts/discover.py to discovered.auto.tfvars.json."
  type = object({
    networks           = optional(map(string), {})
    zones              = optional(map(string), {})
    wlans              = optional(map(string), {})
    policies           = optional(map(string), {})
    network_subnets    = optional(map(string), {})
    network_vlans      = optional(map(number), {})
    homebase_switch_id = optional(string)
  })
  default = {}
}

# ---------------------------------------------------------------------------
# Site and topology
# ---------------------------------------------------------------------------
variable "site" {
  description = "UniFi site name."
  type        = string
  default     = "default"
}

variable "builtin_zone_names" {
  description = "Names of the controller's built-in ZBF zones, looked up by name."
  type        = map(string)
  default = {
    internal = "Internal"
    external = "External"
    hotspot  = "Hotspot"
  }
}

variable "lan_prefix" {
  description = <<-EOT
    First two octets for new networks, taken from the current gateway's LAN.
    Each network is <lan_prefix>.<VLAN id>.0/24, so with a 192.168.1.1 gateway
    Trusted (VLAN 10) is 192.168.10.0/24 and the third octet always equals the
    VLAN. discover.py sets this from the existing Default network; a network
    that already exists keeps its current subnet.
  EOT
  type        = string
  default     = "192.168"
  validation {
    condition     = can(regex("^\\d{1,3}\\.\\d{1,3}$", var.lan_prefix))
    error_message = "lan_prefix must be two octets, e.g. 192.168 or 10.0."
  }
}

variable "homelab" {
  description = "Homelab network for Proxmox guests. Proxmox host uplink must be a trunk (default 'Allow All' port profile) and guests tagged with this VLAN."
  type = object({
    vlan_id = number
    subnet  = optional(string) # default <lan_prefix>.<vlan_id>.0/24
  })
  default = {
    vlan_id = 50
  }
}

variable "homelab_mdns" {
  description = "Also reflect mDNS into Homelab (off by default; the plan only asks for Trusted and IoT)."
  type        = bool
  default     = false
}

# ---------------------------------------------------------------------------
# Home Assistant and Lutron Caseta
# ---------------------------------------------------------------------------
variable "haos" {
  description = "Home Assistant OS. zone is one of: trusted, iot, cameras, homelab. ip defaults to host .10 of that zone's subnet and is pinned by a DHCP reservation."
  type = object({
    ip   = optional(string)
    zone = optional(string, "iot")
    mac  = optional(string)
  })
  default = {}
}

variable "lutron_bridge" {
  description = "Lutron Caseta Smart Bridge. ip is the fixed address its DHCP reservation pins. If it is in the same zone as HAOS no policy is needed (intra-zone traffic is allowed)."
  type = object({
    ip    = optional(string) # default: host .11 of the zone's subnet
    zone  = optional(string, "iot")
    mac   = optional(string)
    ports = optional(list(number), [8081, 8083]) # LEAP API (TLS) and pairing
  })
  default = {}
}

variable "adguard" {
  description = <<-EOT
    AdGuard Home (or another DNS server) on Homelab. Once its mac is known (set
    here, or found by discover from a hostname containing "adguard"), it gets a
    fixed IP (default host .53 of the Homelab subnet), every network's DHCP
    hands it out as the DNS server, and IoT, Cameras and Guest may reach it on
    port 53 only. Set dhcp_dns = false to keep the gateway as DNS.
  EOT
  type = object({
    mac      = optional(string)
    ip       = optional(string)
    dhcp_dns = optional(bool, true)
  })
  default = {}
}

variable "client_macs" {
  description = <<-EOT
    MACs of clients that get a fixed IP, keyed haos / lutron / adguard. Written by
    scripts/discover.py to clients.auto.tfvars.json by matching the hostnames
    the controller already sees, so you don't have to look them up. A mac set
    in var.haos / var.lutron_bridge wins.
  EOT
  type        = map(string)
  default     = {}
}

# ---------------------------------------------------------------------------
# Eufy HomeBase switch port (native VLAN = Cameras)
# ---------------------------------------------------------------------------
variable "homebase_port" {
  description = <<-EOT
    Switch port the HomeBase is plugged into. Leave switch_mac null to skip.
    The jack must run straight to a UniFi switch or a UCG Fiber LAN port: an
    unmanaged switch in between cannot put the HomeBase on VLAN 30.
  EOT
  type = object({
    switch_mac  = optional(string)
    port_number = optional(number)
  })
  default = {}
}

variable "existing_port_overrides" {
  description = <<-EOT
    Port overrides that already exist on the HomeBase switch, keyed by port
    number. Written by scripts/discover.py to switch_ports.auto.tfvars.json so
    managing the HomeBase port does not wipe the switch's other port settings.
  EOT
  type = map(object({
    name                  = optional(string)
    native_networkconf_id = optional(string)
    forward               = optional(string)
    port_profile_id       = optional(string)
    poe_mode              = optional(string)
    op_mode               = optional(string)
    setting_preference    = optional(string)
    tagged_vlan_mgmt      = optional(string)
    excluded_network_ids  = optional(list(string))
    voice_networkconf_id  = optional(string)
    aggregate_num_ports   = optional(number)
  }))
  default = {}
}

variable "device_assignments" {
  description = <<-EOT
    Network chosen for each device, keyed by MAC (e.g. "IoT"). Written by
    `mise run devices:assign` to device_assignments.auto.tfvars.json
    (gitignored); `mise run verify` checks that wired devices are on it.
  EOT
  type        = map(string)
  default     = {}
  validation {
    condition     = alltrue([for n in values(var.device_assignments) : contains(["Trusted", "IoT", "Cameras", "Guest", "Homelab", "Default"], n)])
    error_message = "Each device_assignments value must be Trusted, IoT, Cameras, Guest, Homelab or Default."
  }
}
