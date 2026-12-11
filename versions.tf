terraform {
  # OpenTofu >= 1.8 is needed for variables inside the encryption block.
  required_version = ">= 1.8.0"

  required_providers {
    unifi = {
      # Actively maintained community provider (fork of paultyng/unifi) with
      # Zone-Based Firewall (unifi_firewall_zone, unifi_firewall_policy) and
      # a working IPS setting (unifi_setting.ips). It is still 0.x, where a
      # minor release can change the schema, so the version is pinned exactly.
      # Read the changelog before bumping it, then commit the updated
      # .terraform.lock.hcl (README: Provider checksums).
      source  = "ubiquiti-community/unifi"
      version = "0.70.1"
    }
  }

  # State is kept locally on the machine that runs `tofu`, and encrypted at
  # rest. Imported Wi-Fi passphrases and other controller secrets end up in
  # state, so it must never be stored unencrypted. The passphrase comes from
  # Bitwarden Secrets Manager (TF_VAR_state_passphrase, see README).
  encryption {
    key_provider "pbkdf2" "bws" {
      passphrase = var.state_passphrase
    }
    method "aes_gcm" "bws" {
      keys = key_provider.pbkdf2.bws
    }
    state {
      method   = method.aes_gcm.bws
      enforced = true
    }
    plan {
      method   = method.aes_gcm.bws
      enforced = true
    }
  }
}
