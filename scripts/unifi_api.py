"""Minimal UniFi Network API client shared by discover / snapshot / verify.

Auth, from the environment (injected by `bws run`):
  UNIFI_API_KEY                   preferred: sent as X-API-KEY
  UNIFI_USERNAME + UNIFI_PASSWORD fallback: local-only admin (no 2FA), logs in
                                  via /api/auth/login and uses the session
                                  cookie + CSRF token
Plus UNIFI_API (console URL), optional UNIFI_SITE and UNIFI_INSECURE.
"""
import http.cookiejar
import json
import os
import ssl
import sys
import urllib.error
import urllib.request


class Client:
    def __init__(self):
        self.api = os.environ.get("UNIFI_API", "").rstrip("/")
        self.key = os.environ.get("UNIFI_API_KEY")
        self.user = os.environ.get("UNIFI_USERNAME")
        self.password = os.environ.get("UNIFI_PASSWORD")
        self.site = os.environ.get("UNIFI_SITE", "default")
        if not self.api or not (self.key or (self.user and self.password)):
            sys.exit("Set UNIFI_API plus UNIFI_API_KEY, or UNIFI_USERNAME and UNIFI_PASSWORD "
                     "(run via mise / bin/tf-env so Bitwarden injects them).")
        ctx = ssl.create_default_context()
        if os.environ.get("UNIFI_INSECURE", "").lower() in ("1", "true", "yes"):
            ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
        self.opener = urllib.request.build_opener(
            urllib.request.HTTPSHandler(context=ctx),
            urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.headers = {"Accept": "application/json"}
        self.base = self.api + "/proxy/network"
        self.v1 = f"/api/s/{self.site}"
        self.v2 = f"/v2/api/site/{self.site}"
        if self.key:
            self.headers["X-API-KEY"] = self.key
        else:
            self._login()

    def _login(self):
        body = json.dumps({"username": self.user, "password": self.password, "rememberMe": False}).encode()
        req = urllib.request.Request(self.api + "/api/auth/login", data=body, method="POST",
                                     headers={"Content-Type": "application/json", **self.headers})
        try:
            with self.opener.open(req, timeout=30) as r:
                csrf = r.headers.get("X-Updated-CSRF-Token") or r.headers.get("X-CSRF-Token")
        except urllib.error.HTTPError as e:
            sys.exit(f"UniFi login failed ({e.code}). Use a local-only admin without 2FA.")
        if csrf:
            self.headers["X-CSRF-Token"] = csrf

    def _open(self, path, data=None, method=None, timeout=30):
        headers = dict(self.headers)
        if data is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(data).encode()
        req = urllib.request.Request(self.base + path, data=data, method=method, headers=headers)
        return self.opener.open(req, timeout=timeout)

    def get(self, path):
        with self._open(path) as r:
            body = json.load(r)
        return body["data"] if isinstance(body, dict) and "data" in body else body

    def post(self, path, data, timeout=300):
        with self._open(path, data=data, method="POST", timeout=timeout) as r:
            return json.load(r)

    def put(self, path, data, timeout=60):
        with self._open(path, data=data, method="PUT", timeout=timeout) as r:
            return json.load(r)

    def download(self, path, dest, timeout=300):
        with self._open(path, timeout=timeout) as r, open(dest, "wb") as f:
            f.write(r.read())
