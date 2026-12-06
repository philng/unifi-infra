# Offline test: runs `tofu plan` against a mocked UniFi provider, so it needs
# no controller and no credentials. Run with: tofu test
mock_provider "unifi" {
  mock_data "unifi_firewall_zone" {
    defaults = { id = "000000000000000000000001", networks = [] }
  }
  mock_data "unifi_user_group" {
    defaults = { id = "000000000000000000000002" }
  }
  mock_data "unifi_ap_group" {
    defaults = { id = "000000000000000000000003" }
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
  ips_import              = false # importing isn't supported with a mocked provider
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
    condition     = unifi_network.this["homelab"].vlan_id == 50 && unifi_network.this["homelab"].subnet == "192.168.50.1/24" && unifi_network.this["trusted"].subnet == "192.168.10.1/24"
    error_message = "Homelab network wrong"
  }
  assert {
    condition     = unifi_firewall_zone_policy.this["homelab-to-trusted"].action == "BLOCK" && unifi_firewall_zone_policy.this["homelab-to-trusted"].connection_state_type == "ALL"
    error_message = "Homelab must be blocked from initiating to Trusted"
  }
  assert {
    condition = (
      unifi_firewall_zone_policy.this["homelab-to-trusted-replies"].action == "ALLOW" &&
      unifi_firewall_zone_policy.this["homelab-to-trusted-replies"].connection_state_type == "RESPOND_ONLY" &&
      !unifi_firewall_zone_policy.this["homelab-to-trusted-replies"].auto_allow_return_traffic &&
      join(",", local.policy_pairs["homelab>trusted"]) == "homelab-to-trusted-replies,homelab-to-trusted" &&
      contains(keys(unifi_firewall_zone_policy_order.this), "homelab>trusted")
    )
    error_message = "Replies from Homelab to Trusted must be allowed, ordered before the block"
  }
  assert {
    condition     = alltrue([for k, p in unifi_firewall_zone_policy.this : !p.auto_allow_return_traffic if endswith(k, "-to-external")])
    error_message = "The controller rejects auto return traffic towards External"
  }
  assert {
    condition     = unifi_firewall_zone_policy.this["trusted-to-homelab"].action == "ALLOW" && unifi_firewall_zone_policy.this["trusted-to-homelab"].auto_allow_return_traffic
    error_message = "Trusted must reach Homelab with return traffic"
  }
  assert {
    condition     = length([for k, _ in unifi_firewall_zone_policy.this : k if startswith(k, "haos-to-lutron")]) == 0
    error_message = "HAOS and the bridge both on IoT need no policy"
  }
  assert {
    condition     = unifi_wlan.this["home"].name == "ExampleNet" && unifi_wlan.home_iot.name == "ExampleNet-IoT" && unifi_wlan.this["home_guest"].l2_isolation
    error_message = "SSIDs wrong"
  }
  assert {
    condition     = output.expected.networks["IoT"].subnet == "192.168.20.1/24" && contains(output.expected.policies, "tofu: homelab-to-trusted")
    error_message = "verify.py expectations must reflect the plan"
  }
}

run "plan_haos_in_homelab_lutron_in_iot" {
  command = plan

  variables {
    haos          = { ip = "10.0.50.20", zone = "homelab", mac = "AA:BB:CC:00:00:01" }
    lutron_bridge = { ip = "10.0.20.30", zone = "iot" }
  }

  assert {
    condition     = unifi_firewall_zone_policy.this["haos-to-lutron-8081"].destination.port == 8081
    error_message = "HAOS -> Lutron policy missing"
  }
  assert {
    condition     = contains(keys(unifi_firewall_zone_policy_order.this), "homelab>iot")
    error_message = "Allow must be ordered before the Homelab -> IoT block"
  }
  assert {
    condition     = unifi_user.reservation["haos"].fixed_ip == "10.0.50.20"
    error_message = "HAOS reservation missing"
  }
}

run "reservations_from_discovered_macs" {
  command = plan

  variables {
    client_macs = { haos = "aa:bb:cc:00:00:10", lutron = "AA:BB:CC:00:00:11" }
  }

  assert {
    condition     = unifi_user.reservation["haos"].fixed_ip == "192.168.20.10" && unifi_user.reservation["lutron"].fixed_ip == "192.168.20.11"
    error_message = "HAOS and Lutron bridge must get fixed IPs"
  }
  assert {
    condition     = unifi_user.reservation["lutron"].mac == "aa:bb:cc:00:00:11"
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
    condition     = unifi_network.this["iot"].subnet == "10.1.20.1/24" && unifi_network.this["iot"].dhcp_start == "10.1.20.100" && unifi_network.this["cameras"].subnet == "10.1.30.1/24"
    error_message = "every network is <lan_prefix>.<VLAN>.0/24"
  }
  assert {
    condition     = unifi_user.reservation["haos"].fixed_ip == "10.1.20.10" && unifi_user.reservation["lutron"].fixed_ip == "10.1.20.11"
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
      unifi_user.reservation["files"].fixed_ip == "192.168.50.20" &&
      unifi_user.reservation["files"].local_dns_record == "files.home.arpa" &&
      unifi_user.reservation["files"].mac == "aa:bb:cc:00:00:20" &&
      unifi_user.reservation["files"].network_id == unifi_network.this["homelab"].id
    )
    error_message = "A fixed client gets <prefix>.<host> on its network and <name>.home.arpa"
  }
  assert {
    condition     = unifi_user.reservation["pve"].fixed_ip == "192.168.1.211" && unifi_user.reservation["pve"].network_id == "000000000000000000000004" && unifi_user.reservation["pve"].name == "Proxmox host"
    error_message = "A fixed client on Default uses the Default network's subnet and ID"
  }
  assert {
    condition     = unifi_user.reservation["haos"].local_dns_record == "homeassistant.home.arpa" && unifi_user.reservation["adguard"].local_dns_record == "adguard.home.arpa"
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
    condition     = unifi_dns_record.console[0].name == "unifi.home.arpa" && unifi_dns_record.console[0].type == "A" && unifi_dns_record.console[0].record == "192.168.1.1"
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
      unifi_setting_ips.this[0].ips_mode == "ips" &&
      unifi_setting_ips.this[0].advanced_filtering_preference == "manual" &&
      length(unifi_setting_ips.this[0].enabled_networks) == 6 &&
      contains(unifi_setting_ips.this[0].enabled_networks, "000000000000000000000004") &&
      contains(unifi_setting_ips.this[0].enabled_categories, "emerging-malware") &&
      !contains(unifi_setting_ips.this[0].enabled_categories, "emerging-policy")
    )
    error_message = "IPS blocks on all five managed networks plus Default, with the noisy categories left out"
  }
}

run "ips_disabled_leaves_it_alone" {
  command = plan
  variables {
    ips = { mode = "disabled" }
  }
  assert {
    condition     = length(unifi_setting_ips.this) == 0
    error_message = "mode = disabled doesn't manage the setting"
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
  expect_failures = [unifi_user.reservation]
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
    condition     = unifi_user.reservation["adguard"].fixed_ip == "192.168.50.53" && unifi_user.reservation["adguard"].network_id == unifi_network.this["homelab"].id
    error_message = "AdGuard gets .53 on Homelab"
  }
  assert {
    condition     = unifi_network.this["iot"].dhcp_dns == tolist(["192.168.50.53", "192.168.20.1"]) && unifi_network.this["homelab"].dhcp_dns == tolist(["192.168.50.53", "192.168.50.1"])
    error_message = "Every managed network hands out AdGuard, then its own gateway, as DNS"
  }
  assert {
    condition = alltrue([for s in ["iot", "cameras", "hotspot"] :
      unifi_firewall_zone_policy.this["${s}-to-adguard-dns"].action == "ALLOW" &&
      unifi_firewall_zone_policy.this["${s}-to-adguard-dns"].destination.port == 53 &&
      unifi_firewall_zone_policy.this["${s}-to-adguard-dns"].protocol == "tcp_udp"
    ])
    error_message = "IoT, Cameras and Guest may reach AdGuard on 53 only"
  }
  assert {
    condition     = local.policy_pairs["cameras>homelab"][0] == "cameras-to-adguard-dns" && contains(keys(unifi_firewall_zone_policy_order.this), "hotspot>homelab")
    error_message = "The DNS allow must come before the Cameras/Guest -> Homelab blocks"
  }
}

run "adguard_without_fallback" {
  command = plan
  variables {
    adguard = { mac = "aa:bb:cc:00:00:53", fallback_dns = false }
  }
  assert {
    condition     = alltrue([for k, n in unifi_network.this : n.dhcp_dns == tolist(["192.168.50.53"])])
    error_message = "fallback_dns = false hands out AdGuard only"
  }
}

run "no_adguard_leaves_dns_alone" {
  command = plan
  assert {
    condition     = alltrue([for k, n in unifi_network.this : n.dhcp_dns == null]) && !contains(keys(unifi_user.reservation), "adguard")
    error_message = "Without AdGuard, DHCP DNS is not touched"
  }
}
