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

variable "discovered" {
  description = "IDs of objects that already exist on the controller and match this config. Written by scripts/discover.py to discovered.auto.tfvars.json."
  type = object({
    networks = optional(map(string), {})
    zones    = optional(map(string), {})
    wlans    = optional(map(string), {})
    policies = optional(map(string), {})
    # MACs of every client the controller knows, and local DNS records by
    # name: reservations and the console's name are adopted from these.
    clients     = optional(list(string), [])
    dns_records = optional(map(string), {})
    # Site whose settings (IPS) are adopted. null until discover has run.
    settings_site = optional(string)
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
    gateway  = "Gateway"
  }
}

variable "lan_prefix" {
  description = <<-EOT
    First two octets for new networks, taken from the current gateway's LAN.
    Each network is <lan_prefix>.<VLAN id>.0/24, so with a 192.168.1.1 gateway
    Trusted (VLAN 10) is 192.168.10.0/24 and the third octet always equals the
    VLAN. discover.py sets this from the existing Default network.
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

variable "gateway_lockdown" {
  description = <<-EOT
    Block IoT, Cameras and Homelab from the gateway itself (the console's web
    UI, SSH and API on each network's .1), except DNS, DHCP, NTP and mDNS.
    Set false if something on those networks must manage the console, like
    Home Assistant's UniFi integration.
  EOT
  type        = bool
  default     = true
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

variable "haos_access" {
  description = <<-EOT
    Fixed clients (keys of fixed_clients) that may open connections to Home
    Assistant, and on which TCP ports (default 8123, its web UI and API), in
    site.auto.tfvars:
      haos_access = { <name> = {} }
    Each gets one allow policy from its own address to Home Assistant's, with
    replies. Nothing is needed for a client in Home Assistant's zone (traffic
    inside a zone is allowed) or on Trusted (it can already reach everything).
  EOT
  type = map(object({
    ports = optional(list(number), [8123])
  }))
  default = {}
  validation {
    condition = alltrue([for k, a in var.haos_access :
      length(a.ports) > 0 && alltrue([for p in a.ports : p >= 1 && p <= 65535 && floor(p) == p])
    ])
    error_message = "Each haos_access entry needs at least one port, a whole number from 1 to 65535."
  }
  validation {
    condition     = length(setsubtract(keys(var.haos_access), keys(var.fixed_clients))) == 0
    error_message = "Each haos_access key must be a fixed_clients name (give the device a fixed address first, see README: Fixed addresses and names)."
  }
}

variable "adguard" {
  description = <<-EOT
    AdGuard Home (or another DNS server) on Homelab. Once its mac is known (set
    here, or found by discover from a hostname containing "adguard"), it gets a
    fixed IP (default host .53 of the Homelab subnet), every network's DHCP
    hands it out as the DNS server, and IoT, Cameras and Guest may reach it on
    port 53 only. fallback_dns adds each network's gateway as the second DNS
    server, so names still resolve when AdGuard is down (devices may also use
    it while AdGuard is up). Set dhcp_dns = false to keep the gateway as DNS.
  EOT
  type = object({
    mac          = optional(string)
    ip           = optional(string)
    dhcp_dns     = optional(bool, true)
    fallback_dns = optional(bool, true)
  })
  default = {}
}

variable "fixed_clients" {
  description = <<-EOT
    Devices that get a fixed address and a local DNS name, one line each, in
    site.auto.tfvars (MACs stay out of git). The key is the DNS name:
      files = { network = "homelab", host = 20, mac = "aa:bb:cc:dd:ee:ff" }
    gives 192.168.50.20 and files.home.arpa. network is trusted, iot, cameras,
    guest, homelab or default; host is the last octet, 2-99 (.100 and up is
    the DHCP pool). On default, whose DHCP pool the console manages, any host
    from 2 to 254 is allowed, so a device with a static IP there (like the
    Proxmox host) can keep it. label is the name shown in the UniFi app
    (default: the key).
  EOT
  type = map(object({
    network = string
    host    = number
    mac     = string
    label   = optional(string)
  }))
  default = {}
  validation {
    condition = alltrue([for k, c in var.fixed_clients :
      can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?$", k)) &&
      contains(["trusted", "iot", "cameras", "guest", "homelab", "default"], c.network) &&
      c.host >= 2 && c.host <= (c.network == "default" ? 254 : 99) && floor(c.host) == c.host &&
      can(regex("^([0-9a-fA-F]{2}:){5}[0-9a-fA-F]{2}$", c.mac))
    ])
    error_message = "Each fixed_clients key must be a DNS label (a-z, 0-9, -), network one of trusted, iot, cameras, guest, homelab, default, host a whole number from 2 to 99 (2 to 254 on default), and mac like aa:bb:cc:dd:ee:ff."
  }
}

variable "local_domain" {
  description = "Domain for local DNS names (<name>.home.arpa). home.arpa is reserved for home networks (RFC 8375)."
  type        = string
  default     = "home.arpa"
}

variable "ips" {
  description = <<-EOT
    Intrusion prevention (security.tf). mode: ips (block), ids (log only) or
    disabled (off). categories: the threat categories to match; the default
    leaves out the noisy ones. Use only names the console offers: it drops
    unknown ones, and the apply then fails.
  EOT
  type = object({
    mode = optional(string, "ips")
    categories = optional(list(string), [
      "botcc", "ciarmy", "compromised", "dshield", "malicious-hosts", "dark-web-blocker-list",
      "emerging-malware", "emerging-exploit", "emerging-attackresponse", "emerging-shellcode",
      "emerging-worm", "emerging-scan", "emerging-dos", "emerging-mobile", "emerging-activex",
      "emerging-webserver", "emerging-webapps", "emerging-webclient", "emerging-sql",
      "emerging-netbios", "emerging-rpc", "emerging-snmp", "emerging-telnet", "emerging-ftp",
      "emerging-tftp", "emerging-smtp", "emerging-imap", "emerging-pop3", "emerging-voip",
    ])
  })
  default = {}
  validation {
    condition     = contains(["ips", "ids", "disabled"], var.ips.mode) && length(var.ips.categories) > 0
    error_message = "ips.mode must be ips, ids or disabled, and ips.categories can't be empty."
  }
}

variable "console_name" {
  description = "Local DNS name for the UniFi console (<name>.home.arpa, at the gateway's Default address). null for none."
  type        = string
  default     = "unifi"
  validation {
    condition     = var.console_name == null || can(regex("^[a-z0-9]([a-z0-9-]*[a-z0-9])?$", var.console_name))
    error_message = "console_name must be a DNS label (a-z, 0-9, -) or null."
  }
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
