# Offline test: runs `tofu plan` against a mocked UniFi provider, so it needs
# no controller and no credentials. Run with: tofu test
mock_provider "unifi" {
  mock_data "unifi_firewall_zone" {
    defaults = { id = "000000000000000000000001", network_ids = [] }
  }
  mock_data "unifi_client_qos_rate" {
    defaults = { id = "000000000000000000000002" }
  }
  mock_data "unifi_network" {
    defaults = { id = "000000000000000000000004", subnet = "192.168.1.1/24" }
  }
}

variables {
  state_passphrase        = "test-only-passphrase-not-real"
  wifi_passphrase_trusted = "x"
  wifi_passphrase_iot     = "y"
  wifi_passphrase_guest   = "z"
  ssid_base               = "ExampleNet"
}

run "plan_network_plan" {
  command = plan

  assert {
    condition     = length(unifi_network.this) == 5
    error_message = "expected Trusted, IoT, Cameras, Guest, Homelab"
  }
  assert {
    condition     = unifi_network.this["trusted"].multicast_dns && unifi_network.this["iot"].multicast_dns && !unifi_network.this["cameras"].multicast_dns
    error_message = "mDNS should be on for Trusted and IoT only"
  }
  assert {
    condition     = unifi_network.this["guest"].purpose == "corporate" && unifi_network.this["guest"].firewall_zone_id == "000000000000000000000001" && !unifi_network.this["guest"].multicast_dns
    error_message = "Guest must be a corporate network pinned to the Hotspot zone, mDNS off"
  }
  assert {
    condition     = output.expected.zones["Hotspot"] == ["Guest"]
    error_message = "verify must check Guest is in Hotspot"
  }
  assert {
    condition     = unifi_network.this["homelab"].vlan == 50 && unifi_network.this["homelab"].subnet == "192.168.50.1/24" && unifi_network.this["trusted"].subnet == "192.168.10.1/24"
    error_message = "Homelab network wrong"
  }
  assert {
    condition = (
      length([for k, p in unifi_firewall_policy.allow : k if p.connection_state_type != "ALL"]) == 0 &&
      length([for k, _ in local.policies : k if strcontains(k, "replies")]) == 0 &&
      !contains(keys(local.policies), "homelab-to-trusted") &&
      !contains(keys(local.policies), "trusted-to-ha-8123") &&
      length(local.policy_groups.block) == length(local.gateway_policies)
    )
    error_message = "Cannot-initiate pairs are left to the console's default block: the only blocks are the gateway lockdown"
  }
  assert {
    condition     = alltrue([for k, p in unifi_firewall_policy.allow : !p.create_allow_respond if endswith(k, "-to-external")])
    error_message = "The controller rejects auto return traffic towards External"
  }
  assert {
    condition     = unifi_firewall_policy.allow["trusted-to-homelab"].action == "ALLOW" && unifi_firewall_policy.allow["trusted-to-homelab"].create_allow_respond
    error_message = "Trusted must reach Homelab with return traffic"
  }
  assert {
    condition     = length([for k, _ in unifi_firewall_policy.allow : k if startswith(k, "haos-to-lutron")]) == 0
    error_message = "HAOS and the bridge both on IoT need no policy"
  }
  assert {
    condition     = unifi_wlan.this["home"].name == "ExampleNet" && unifi_wlan.home_iot.name == "ExampleNet-IoT" && unifi_wlan.this["home_guest"].l2_isolation
    error_message = "SSIDs wrong"
  }
  assert {
    condition     = output.expected.networks["IoT"].subnet == "192.168.20.1/24" && contains(output.expected.policies, "tofu: trusted-to-homelab") && !contains(output.expected.policies, "tofu: homelab-to-trusted")
    error_message = "verify.py expectations must reflect the plan"
  }
  assert {
    condition = (
      length(output.expected.default_block) == 15 &&
      contains(output.expected.default_block, ["Homelab", "Trusted"]) &&
      contains(output.expected.default_block, ["Hotspot", "Internal"]) &&
      !contains(output.expected.default_block, ["Trusted", "IoT"])
    )
    error_message = "verify must check the console's default block for every cannot-initiate pair, and only those"
  }
}

run "gateway_locked_down_for_untrusted_zones" {
  command = plan
  assert {
    condition = alltrue([for src in ["iot", "cameras", "homelab"] :
      unifi_firewall_policy.block["${src}-to-gateway-tcp"].protocol == "tcp" &&
      unifi_firewall_policy.block["${src}-to-gateway-tcp"].destination.port == "53" &&
      unifi_firewall_policy.block["${src}-to-gateway-tcp"].destination.match_opposite_ports &&
      unifi_firewall_policy.block["${src}-to-gateway-udp"].protocol == "udp" &&
      unifi_firewall_policy.block["${src}-to-gateway-udp"].destination.port == "53,67,123,5353" &&
      unifi_firewall_policy.block["${src}-to-gateway-udp"].destination.port_matching_type == "SPECIFIC" &&
      unifi_firewall_policy.block["${src}-to-gateway-udp"].destination.match_opposite_ports
    ])
    error_message = "IoT, Cameras and Homelab reach the gateway on DNS (TCP/UDP), DHCP, NTP and mDNS only"
  }
  assert {
    condition     = length([for k, _ in local.policies : k if startswith(k, "trusted-to-gateway") || startswith(k, "hotspot-to-gateway") || startswith(k, "internal-to-gateway")]) == 0
    error_message = "Trusted, Mgmt and Guest keep the gateway as the controller has it"
  }
  assert {
    condition     = alltrue([for k, p in unifi_firewall_policy.block : p.destination.match_opposite_ports])
    error_message = "Every block is a gateway lockdown with its open ports"
  }
  assert {
    condition     = contains(output.expected.policies, "tofu: iot-to-gateway-tcp")
    error_message = "verify must check the gateway policies"
  }
}

run "gateway_lockdown_off" {
  command = plan
  variables {
    gateway_lockdown = false
  }
  assert {
    condition     = length([for k, _ in local.policies : k if strcontains(k, "-to-gateway-")]) == 0
    error_message = "gateway_lockdown = false adds no gateway policies"
  }
}

run "plan_haos_in_homelab_lutron_in_iot" {
  command = plan

  variables {
    haos          = { ip = "10.0.50.20", zone = "homelab", mac = "AA:BB:CC:00:00:01" }
    lutron_bridge = { ip = "10.0.20.30", zone = "iot" }
  }

  assert {
    condition     = unifi_firewall_policy.allow["haos-to-lutron-8081"].destination.port == "8081"
    error_message = "HAOS -> Lutron policy missing"
  }
  assert {
    condition     = contains(output.expected.default_block, ["Homelab", "IoT"]) && unifi_firewall_policy.allow["haos-to-lutron-8081"].create_allow_respond
    error_message = "Homelab -> IoT stays blocked by default, with HAOS -> Lutron (and its return traffic) as the exception"
  }
  assert {
    condition     = unifi_client.reservation["haos"].fixed_ip == "10.0.50.20"
    error_message = "HAOS reservation missing"
  }
}

run "reservations_from_discovered_macs" {
  command = plan

  variables {
    client_macs = { haos = "aa:bb:cc:00:00:10", lutron = "AA:BB:CC:00:00:11" }
  }

  assert {
    condition     = unifi_client.reservation["haos"].fixed_ip == "192.168.20.10" && unifi_client.reservation["lutron"].fixed_ip == "192.168.20.11"
    error_message = "HAOS and Lutron bridge must get fixed IPs"
  }
  assert {
    condition     = unifi_client.reservation["lutron"].mac == "aa:bb:cc:00:00:11"
    error_message = "MAC should be normalised to lower case"
  }
}

run "subnets_follow_lan_prefix" {
  command = plan

  variables {
    lan_prefix  = "10.1"
    client_macs = { haos = "aa:bb:cc:00:00:10", lutron = "aa:bb:cc:00:00:11" }
  }

  assert {
    condition     = unifi_network.this["iot"].subnet == "10.1.20.1/24" && unifi_network.this["iot"].dhcp_server.start == "10.1.20.100" && unifi_network.this["cameras"].subnet == "10.1.30.1/24"
    error_message = "every network is <lan_prefix>.<VLAN>.0/24"
  }
  assert {
    condition     = unifi_client.reservation["haos"].fixed_ip == "10.1.20.10" && unifi_client.reservation["lutron"].fixed_ip == "10.1.20.11"
    error_message = "reservations follow the IoT subnet"
  }
}

run "fixed_clients_get_address_and_name" {
  command = plan
  variables {
    client_macs = { haos = "aa:bb:cc:00:00:10", adguard = "aa:bb:cc:00:00:53" }
    fixed_clients = {
      files  = { network = "homelab", host = 20, mac = "AA:BB:CC:00:00:20" }
      pve    = { network = "default", host = 211, mac = "aa:bb:cc:00:00:05", label = "Proxmox host" }
      kodi-1 = { network = "trusted", host = 30, mac = "aa:bb:cc:00:00:30" }
    }
  }
  assert {
    condition = (
      unifi_client.reservation["files"].fixed_ip == "192.168.50.20" &&
      unifi_client.reservation["files"].local_dns_record == "files.home.arpa" &&
      unifi_client.reservation["files"].mac == "aa:bb:cc:00:00:20" &&
      unifi_client.reservation["files"].fixed_ip_network_id == unifi_network.this["homelab"].id
    )
    error_message = "A fixed client gets <prefix>.<host> on its network and <name>.home.arpa"
  }
  assert {
    condition     = unifi_client.reservation["pve"].fixed_ip == "192.168.1.211" && unifi_client.reservation["pve"].fixed_ip_network_id == "000000000000000000000004" && unifi_client.reservation["pve"].name == "Proxmox host"
    error_message = "A fixed client on Default uses the Default network's subnet and ID"
  }
  assert {
    condition     = unifi_client.reservation["haos"].local_dns_record == "homeassistant.home.arpa" && unifi_client.reservation["adguard"].local_dns_record == "adguard.home.arpa"
    error_message = "Built-in reservations get DNS names too"
  }
  assert {
    condition     = output.addresses.fixed["files.home.arpa"] == "192.168.50.20" && output.expected.dns_names["aa:bb:cc:00:00:20"] == "files.home.arpa" && output.expected.local_dns.gateway == "192.168.50.1"
    error_message = "Outputs list the names for verify and adguard:local-dns"
  }
}

run "console_gets_a_name" {
  command = plan
  assert {
    condition     = unifi_dns_record.console[0].name == "unifi.home.arpa" && unifi_dns_record.console[0].record_type == "A" && unifi_dns_record.console[0].value == "192.168.1.1"
    error_message = "The console gets unifi.home.arpa at the gateway's Default address"
  }
}

run "networks_use_local_domain" {
  command = plan
  assert {
    condition     = alltrue([for n in unifi_network.this : n.domain_name == "home.arpa"])
    error_message = "Every managed network hands out home.arpa so DHCP hostnames get local names"
  }
}

run "ips_blocks_on_every_network" {
  command = plan
  assert {
    condition = (
      output.expected.ips.mode == "ips" &&
      length(output.expected.ips.networks) == 6 &&
      contains(output.expected.ips.networks, "Default") &&
      contains(output.expected.ips.categories, "emerging-malware") &&
      !contains(output.expected.ips.categories, "emerging-policy")
    )
    error_message = "IPS blocks on all five managed networks plus Default, with the noisy categories left out"
  }
  assert {
    condition = (
      unifi_setting.this.ips.ips_mode == "ips" &&
      unifi_setting.this.ips.advanced_filtering_preference == "manual" &&
      unifi_setting.this.ips.memory_optimized &&
      length(unifi_setting.this.ips.enabled_networks) == 6 &&
      unifi_setting.this.ips.enabled_networks[5] == "000000000000000000000004" &&
      unifi_setting.this.ips.enabled_categories == tolist(var.ips.categories) &&
      unifi_setting.this.ips.suppression == null && unifi_setting.this.ips.ad_blocking_network_ids == null
    )
    error_message = "unifi_setting sets mode, manual filtering, memory optimization, the six networks (Default last) and the categories, and leaves suppressions and ad blocking to the console"
  }
}

run "ips_disabled_turns_it_off" {
  command = plan
  variables {
    ips = { mode = "disabled" }
  }
  assert {
    condition     = output.expected.ips == null && unifi_setting.this.ips.ips_mode == "disabled"
    error_message = "mode = disabled turns IPS off, and verify skips it"
  }
}

run "ips_bad_mode_rejected" {
  command = plan
  variables {
    ips = { mode = "ipsInline" }
  }
  expect_failures = [var.ips]
}

run "console_name_off" {
  command = plan
  variables {
    console_name = null
  }
  assert {
    condition     = length(unifi_dns_record.console) == 0
    error_message = "console_name = null adds no record"
  }
}

run "console_name_clash_fails" {
  command = plan
  variables {
    fixed_clients = { unifi = { network = "homelab", host = 20, mac = "aa:bb:cc:00:00:20" } }
  }
  expect_failures = [unifi_dns_record.console]
}

run "fixed_client_address_clash_fails" {
  command = plan
  variables {
    client_macs   = { haos = "aa:bb:cc:00:00:10" }
    fixed_clients = { clash = { network = "iot", host = 10, mac = "aa:bb:cc:00:00:99" } }
  }
  expect_failures = [unifi_client.reservation]
}

run "fixed_client_host_in_dhcp_pool_rejected" {
  command = plan
  variables {
    fixed_clients = { pool = { network = "iot", host = 150, mac = "aa:bb:cc:00:00:98" } }
  }
  expect_failures = [var.fixed_clients]
}

run "adguard_dns_for_every_network" {
  command = plan
  variables {
    adguard = { mac = "aa:bb:cc:00:00:53" }
  }
  assert {
    condition     = unifi_client.reservation["adguard"].fixed_ip == "192.168.50.53" && unifi_client.reservation["adguard"].fixed_ip_network_id == unifi_network.this["homelab"].id
    error_message = "AdGuard gets .53 on Homelab"
  }
  assert {
    condition     = unifi_network.this["iot"].dhcp_server.dns.servers == tolist(["192.168.50.53", "192.168.20.1"]) && unifi_network.this["homelab"].dhcp_server.dns.servers == tolist(["192.168.50.53", "192.168.50.1"])
    error_message = "Every managed network hands out AdGuard, then its own gateway, as DNS"
  }
  assert {
    condition = alltrue([for s in ["iot", "cameras", "hotspot"] :
      unifi_firewall_policy.allow["${s}-to-adguard-dns"].action == "ALLOW" &&
      unifi_firewall_policy.allow["${s}-to-adguard-dns"].destination.port == "53" &&
      unifi_firewall_policy.allow["${s}-to-adguard-dns"].protocol == "tcp_udp"
    ])
    error_message = "IoT, Cameras and Guest may reach AdGuard on 53 only"
  }
  assert {
    condition     = contains(output.expected.default_block, ["Cameras", "Homelab"]) && contains(output.expected.default_block, ["Hotspot", "Homelab"]) && unifi_firewall_policy.allow["cameras-to-adguard-dns"].create_allow_respond
    error_message = "Apart from DNS to AdGuard, Cameras and Guest stay blocked from Homelab by default"
  }
}

run "adguard_without_fallback" {
  command = plan
  variables {
    adguard = { mac = "aa:bb:cc:00:00:53", fallback_dns = false }
  }
  assert {
    condition     = alltrue([for k, n in unifi_network.this : n.dhcp_server.dns.servers == tolist(["192.168.50.53"])])
    error_message = "fallback_dns = false hands out AdGuard only"
  }
}

run "no_adguard_leaves_dns_alone" {
  command = plan
  assert {
    condition     = alltrue([for k, n in unifi_network.this : n.dhcp_server.dns == null]) && !contains(keys(unifi_client.reservation), "adguard")
    error_message = "Without AdGuard, DHCP DNS is not touched"
  }
}

run "homelab_box_reaches_home_assistant" {
  command = plan
  variables {
    fixed_clients = {
      box   = { network = "homelab", host = 20, mac = "aa:bb:cc:00:00:20" }
      nas   = { network = "homelab", host = 21, mac = "aa:bb:cc:00:00:21" }
      plug  = { network = "iot", host = 30, mac = "aa:bb:cc:00:00:30" }
      phone = { network = "trusted", host = 30, mac = "aa:bb:cc:00:00:31" }
    }
    haos_access = { box = {}, nas = { ports = [8123, 22] }, plug = {}, phone = {} }
  }
  assert {
    condition = (
      local.policies["box-to-haos"].src == "homelab" && local.policies["box-to-haos"].dst == "iot" &&
      unifi_firewall_policy.allow["box-to-haos"].source.ips == tolist(["192.168.50.20"]) &&
      unifi_firewall_policy.allow["box-to-haos"].destination.ips == tolist(["192.168.20.10"]) &&
      unifi_firewall_policy.allow["box-to-haos"].protocol == "tcp" &&
      unifi_firewall_policy.allow["box-to-haos"].destination.port == "8123" &&
      unifi_firewall_policy.allow["box-to-haos"].create_allow_respond
    )
    error_message = "A Homelab box reaches only Home Assistant's address on TCP 8123, with replies"
  }
  assert {
    condition     = unifi_firewall_policy.allow["nas-to-haos"].destination.port == "8123,22"
    error_message = "haos_access ports are one policy per client"
  }
  assert {
    condition     = !contains(keys(local.policies), "plug-to-haos") && !contains(keys(local.policies), "phone-to-haos")
    error_message = "Clients in HA's zone or on Trusted need no policy"
  }
  assert {
    condition     = contains(output.expected.default_block, ["Homelab", "IoT"]) && contains(output.expected.policies, "tofu: box-to-haos")
    error_message = "The rest of Homelab -> IoT stays blocked by default, and verify checks the new policy"
  }
}

run "haos_access_needs_a_fixed_client" {
  command = plan
  variables {
    haos_access = { box = {} }
  }
  expect_failures = [var.haos_access]
}
