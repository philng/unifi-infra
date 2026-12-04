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
  description = "Base SSID name. SSIDs are <base>, <base>-IoT and <base>-Guest."
  type        = string
  default     = "MyRouterFast"
}

# ---------------------------------------------------------------------------
# Rollout stage, following the plan's build order so nothing drops at once:
#   0  import existing config only (read-only, protected); create nothing
#   1  create networks (VLANs) - no clients on them yet, safe
#   2  zones + firewall policies
#   3  SSIDs + DHCP reservations (HA at 10.0.20.10) - devices start moving
#   4  HomeBase switch port -> Cameras native VLAN (then restart the HomeBase)
# ---------------------------------------------------------------------------
variable "stage" {
  description = "Rollout stage 0-4, see comment above. Raise one step at a time."
  type        = number
  default     = 0
  validation {
    condition     = contains([0, 1, 2, 3, 4], var.stage)
    error_message = "stage must be 0, 1, 2, 3 or 4."
  }
}

variable "discovered" {
  description = "IDs of objects that already exist on the controller and match this config. Written by scripts/discover.py to discovered.auto.tfvars.json."
  type = object({
    networks           = optional(map(string), {})
    zones              = optional(map(string), {})
    wlans              = optional(map(string), {})
    policies           = optional(map(string), {})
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

variable "homelab" {
  description = "Homelab network for Proxmox guests. Proxmox host uplink must be a trunk (default 'Allow All' port profile) and guests tagged with this VLAN."
  type = object({
    vlan_id = number
    subnet  = string
  })
  default = {
    vlan_id = 50
    subnet  = "10.0.50.0/24"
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
  description = "Home Assistant OS. zone is one of: internal, trusted, iot, cameras, homelab. mac (optional) creates a DHCP reservation for ip."
  type = object({
    ip   = string
    zone = string
    mac  = optional(string)
  })
  default = {
    ip   = "10.0.20.10"
    zone = "iot"
  }
}

variable "lutron_bridge" {
  description = "Lutron Caseta Smart Bridge. ip is the fixed address its DHCP reservation pins. If it is in the same zone as HAOS no policy is needed (intra-zone traffic is allowed)."
  type = object({
    ip    = optional(string, "10.0.20.11")
    zone  = optional(string, "iot")
    mac   = optional(string)
    ports = optional(list(number), [8081, 8083]) # LEAP API (TLS) and pairing
  })
  default = {}
}

variable "client_macs" {
  description = <<-EOT
    MACs of clients that get a fixed IP, keyed haos / lutron. Written by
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
