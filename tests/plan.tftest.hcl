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
}

variables {
  state_passphrase        = "test-only-passphrase-not-real"
  wifi_passphrase_trusted = "x"
  wifi_passphrase_iot     = "y"
  wifi_passphrase_guest   = "z"
  ssid_base               = "ExampleNet"
  stage                   = 5
}

run "stage_0_creates_nothing" {
  command = plan
  variables {
    stage = 0
  }
  assert {
    condition     = length(unifi_network.this) == 0 && length(unifi_firewall_zone_policy.this) == 0 && length(unifi_wlan.this) == 0
    error_message = "stage 0 must only import"
  }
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
    condition     = length(unifi_device.homebase_switch) == 0
    error_message = "HomeBase port is skipped until switch MAC and port are set"
  }
  assert {
    condition     = unifi_wlan.this["home"].name == "ExampleNet" && unifi_wlan.home_iot[0].name == "ExampleNet-IoT" && unifi_wlan.this["home_guest"].l2_isolation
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
    homebase_port = { switch_mac = "AA:BB:CC:00:00:99", port_number = 5 }
    existing_port_overrides = {
      "1" = { name = "Uplink", forward = "all" }
    }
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
    condition     = length(unifi_device.homebase_switch[0].port_override) == 2
    error_message = "Existing port overrides must be kept alongside the HomeBase port"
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

run "existing_subnet_kept_at_stage_1" {
  command = plan

  variables {
    stage      = 1
    lan_prefix = "10.1"
    discovered = { network_subnets = { iot = "172.16.20.1/24" } }
  }

  assert {
    condition     = unifi_network.this["iot"].subnet == "172.16.20.1/24" && unifi_network.this["cameras"].subnet == "10.1.30.1/24"
    error_message = "stage 1 must adopt the existing IoT subnet unchanged; new ones follow lan_prefix"
  }
}

run "existing_subnet_renumbered_from_stage_2" {
  command = plan

  variables {
    lan_prefix  = "10.1"
    discovered  = { network_subnets = { iot = "172.16.20.1/24" } }
    client_macs = { haos = "aa:bb:cc:00:00:10", lutron = "aa:bb:cc:00:00:11" }
  }

  assert {
    condition     = unifi_network.this["iot"].subnet == "10.1.20.1/24" && unifi_network.this["iot"].dhcp_start == "10.1.20.6"
    error_message = "from stage 2 every network follows <lan_prefix>.<VLAN>.0/24"
  }
  assert {
    condition     = unifi_user.reservation["haos"].fixed_ip == "10.1.20.10" && unifi_user.reservation["lutron"].fixed_ip == "10.1.20.11"
    error_message = "reservations follow the renumbered IoT subnet"
  }
}

# Example site: Trusted already on VLAN 10 with a .77 subnet, IoT on
# VLAN 30 (the plan's Cameras VLAN) with a .88 subnet. (Network IDs are left
# out: import blocks crash the mock provider.)
run "adopted_networks_move_and_cameras_waits_stage_1" {
  command = plan

  variables {
    stage      = 1
    lan_prefix = "192.168"
    discovered = {
      network_subnets = { trusted = "192.168.77.1/24", iot = "192.168.88.1/24" }
      network_vlans   = { trusted = 10, iot = 30 }
    }
  }

  assert {
    condition     = unifi_network.this["trusted"].subnet == "192.168.77.1/24" && unifi_network.this["iot"].vlan_id == 30 && unifi_network.this["iot"].subnet == "192.168.88.1/24"
    error_message = "stage 1 must adopt existing networks with their current VLAN and subnet"
  }
  assert {
    condition     = !contains(keys(unifi_network.this), "cameras") && contains(keys(unifi_network.this), "guest")
    error_message = "Cameras must wait while IoT still holds VLAN 30; free VLANs are created"
  }
}

run "adopted_networks_move_and_cameras_waits_stage_2" {
  command = plan

  variables {
    stage      = 2
    lan_prefix = "192.168"
    discovered = {
      network_subnets = { trusted = "192.168.77.1/24", iot = "192.168.88.1/24" }
      network_vlans   = { trusted = 10, iot = 30 }
    }
  }

  assert {
    condition     = unifi_network.this["trusted"].subnet == "192.168.10.1/24" && unifi_network.this["iot"].vlan_id == 20 && unifi_network.this["iot"].subnet == "192.168.20.1/24"
    error_message = "stage 2 must move Trusted to .10 and IoT to VLAN 20 / .20"
  }
  assert {
    condition     = !contains(keys(unifi_network.this), "cameras")
    error_message = "Cameras is created only after IoT has left VLAN 30"
  }
}

run "adopted_networks_move_and_cameras_waits_stage_3" {
  command = plan

  variables {
    stage      = 3
    lan_prefix = "192.168"
    discovered = {
      network_subnets = { trusted = "192.168.77.1/24", iot = "192.168.88.1/24" }
      network_vlans   = { trusted = 10, iot = 30 }
    }
  }

  assert {
    condition     = unifi_network.this["cameras"].vlan_id == 30 && unifi_network.this["cameras"].subnet == "192.168.30.1/24"
    error_message = "stage 3 creates Cameras on VLAN 30"
  }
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
    condition     = alltrue([for k, n in unifi_network.this : n.dhcp_dns == tolist(["192.168.50.53"])])
    error_message = "Every managed network hands out AdGuard as DNS"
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

run "no_adguard_leaves_dns_alone" {
  command = plan
  assert {
    condition     = alltrue([for k, n in unifi_network.this : n.dhcp_dns == null]) && !contains(keys(unifi_user.reservation), "adguard")
    error_message = "Without AdGuard, DHCP DNS is not touched"
  }
}
