#!/usr/bin/env python3
"""Put the Cameras key (PPSK) on the IoT SSID.

    mise run wifi:ppsk

The plan has one IoT SSID with two passwords: TF_VAR_wifi_passphrase_iot puts
a device on IoT, WIFI_PPSK_CAMERAS puts it on Cameras (private pre-shared
keys). The provider can't manage PPSK, so this sets it through the controller
API: both keys, each on its network. Keys you added yourself for other
networks are kept; an older key for IoT or Cameras is replaced, so a rotated
password stops working. Idempotent; passwords are never printed. Needs the IoT
SSID and the Cameras network to exist (run it after `mise run apply`).
"""
import os
import sys

sys.path.insert(0, os.path.dirname(__file__))
from unifi_api import Client  # noqa: E402


def desired_keys(existing, wanted):
    """Existing keys minus any for our networks or passwords, then ours."""
    ours_net = {k["networkconf_id"] for k in wanted}
    ours_pw = {k["password"] for k in wanted}
    keep = [k for k in existing or [] if k.get("networkconf_id") not in ours_net and k.get("password") not in ours_pw]
    return keep + wanted


def missing_keys(wlan, wanted):
    """The wanted keys the SSID doesn't have yet (all of them while PPSK is off)."""
    if not wlan.get("private_preshared_keys_enabled"):
        return list(wanted)
    have = {(k.get("networkconf_id"), k.get("password")) for k in wlan.get("private_preshared_keys") or []}
    return [k for k in wanted if (k["networkconf_id"], k["password"]) not in have]


def has_keys(wlan, wanted):
    return not missing_keys(wlan, wanted)


def main():
    env = {k: os.environ.get(k) for k in ("TF_VAR_ssid_base", "TF_VAR_wifi_passphrase_iot", "WIFI_PPSK_CAMERAS")}
    missing = [k for k, v in env.items() if not v]
    if missing:
        sys.exit(f"Missing from Bitwarden: {', '.join(missing)} (mise run secrets:setup).")
    ssid = f"{env['TF_VAR_ssid_base']}-IoT"

    c = Client()
    nets = {n.get("name"): n["_id"] for n in c.get(c.v1 + "/rest/networkconf")}
    wlan = next((w for w in c.get(c.v1 + "/rest/wlanconf") if w.get("name") == ssid), None)
    absent = [n for n in ("IoT", "Cameras") if n not in nets] + ([] if wlan else ["the IoT SSID"])
    if absent:
        sys.exit(f"Not on the controller yet: {', '.join(absent)}. Run mise run plan and mise run apply first.")

    wanted = [
        {"networkconf_id": nets["IoT"], "password": env["TF_VAR_wifi_passphrase_iot"]},
        {"networkconf_id": nets["Cameras"], "password": env["WIFI_PPSK_CAMERAS"]},
    ]
    if has_keys(wlan, wanted):
        print("IoT SSID: Cameras and IoT keys already set. Nothing to do.")
        return
    keys = desired_keys(wlan.get("private_preshared_keys"), wanted)
    c.put(f"{c.v1}/rest/wlanconf/{wlan['_id']}",
          {"private_preshared_keys_enabled": True, "private_preshared_keys": keys})
    after = next(w for w in c.get(c.v1 + "/rest/wlanconf") if w["_id"] == wlan["_id"])
    names = {v: k for k, v in nets.items()}
    still = [names.get(k["networkconf_id"], "?") for k in missing_keys(after, wanted)]
    if still:
        sys.exit(f"The controller didn't keep the key(s) for: {', '.join(still)} "
                 f"(PPSK {'on' if after.get('private_preshared_keys_enabled') else 'off'}). "
                 "Add them in the UniFi app instead (README, Cameras key on the IoT Wi-Fi).")
    print(f"IoT SSID: {len(keys)} keys set (IoT password -> IoT, WIFI_PPSK_CAMERAS -> Cameras). "
          "Devices using the IoT password stay on IoT.")


if __name__ == "__main__":
    main()
