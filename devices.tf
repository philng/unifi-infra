# ---------------------------------------------------------------------------
# HomeBase switch port: native VLAN = Cameras (30).
#
# A unifi_device owns ALL port overrides on that switch, so the switch's
# existing overrides are loaded from switch_ports.auto.tfvars.json (written by
# scripts/discover.py) and only the HomeBase port is changed.
# ---------------------------------------------------------------------------
locals {
  manage_homebase_port = var.stage >= 4 && var.homebase_port.switch_mac != null && var.homebase_port.port_number != null

  homebase_override = {
    for n in(local.manage_homebase_port ? [var.homebase_port.port_number] : []) :
    tostring(n) => merge(
      try(var.existing_port_overrides[tostring(n)], {}),
      {
        name                  = "HomeBase"
        native_networkconf_id = unifi_network.this["cameras"].id
        forward               = "native"
        setting_preference    = "manual"
        port_profile_id       = null
      },
    )
  }

  switch_port_overrides = merge(var.existing_port_overrides, local.homebase_override)
}

resource "unifi_device" "homebase_switch" {
  count = local.manage_homebase_port ? 1 : 0

  mac               = lower(var.homebase_port.switch_mac)
  allow_adoption    = false
  forget_on_destroy = false

  dynamic "port_override" {
    for_each = local.switch_port_overrides
    content {
      number                = tonumber(port_override.key)
      name                  = try(port_override.value.name, null)
      native_networkconf_id = try(port_override.value.native_networkconf_id, null)
      forward               = try(port_override.value.forward, null)
      port_profile_id       = try(port_override.value.port_profile_id, null)
      poe_mode              = try(port_override.value.poe_mode, null)
      op_mode               = try(port_override.value.op_mode, null)
      setting_preference    = try(port_override.value.setting_preference, null)
      tagged_vlan_mgmt      = try(port_override.value.tagged_vlan_mgmt, null)
      excluded_network_ids  = try(port_override.value.excluded_network_ids, null)
      voice_networkconf_id  = try(port_override.value.voice_networkconf_id, null)
      aggregate_num_ports   = try(port_override.value.aggregate_num_ports, null)
    }
  }

  lifecycle {
    prevent_destroy = true
    # Only port overrides are managed here; leave radios, LEDs and name alone.
    ignore_changes = [name, radio, ether_lighting]
  }
}
