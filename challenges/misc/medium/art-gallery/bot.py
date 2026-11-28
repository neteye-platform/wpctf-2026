#!/usr/bin/env python3
"""Keep a few background accounts active in the art gallery."""

import http.cookiejar
import json
import logging
import os
import random
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path


API = os.environ.get("ART_GALLERY_API", "http://127.0.0.1:8080")
CREDENTIALS = Path(os.environ.get("ART_GALLERY_BOT_CREDENTIALS", "/run/art-gallery/accounts.json"))
ADMIN = "admin_bot"
ADMIN_CYCLE_SECONDS = 30
ADMIN_ONLINE_SECONDS = 20
VISITOR_PING_MIN_SECONDS = 20
VISITOR_PING_MAX_SECONDS = 60
VISITOR_DISCONNECT_CHANCE = 0.30
VISITOR_DISCONNECT_MIN_SECONDS = 60
VISITOR_DISCONNECT_MAX_SECONDS = 180
OTHER_ACCOUNTS = {
    "chloe_price": "Everybody lies. No exceptions.",
    "max_caulfield": "Ready for the mosh pit, shaka brah.",
    "rachel_amber": "Somewhere between the storm and the stars.",
    "victoria_chase": "Why don't you go and f*ck your selfy.",
    "alex_chen": "For the first time in years, I really let myself believe.",
    "steph_gingrich": "Are you single? Semi-single? Taken? But still down to get drunk and make out?",
}

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")


class ApiClient:
    def __init__(self):
        self.cookies = http.cookiejar.CookieJar()
        self.opener = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(self.cookies))

    def request(self, method, path, fields=None):
        body = None
        headers = {}
        if fields is not None:
            body = urllib.parse.urlencode(fields).encode()
            headers["Content-Type"] = "application/x-www-form-urlencoded"
        request = urllib.request.Request(API + path, data=body, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=10) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            return error.code, error.read()

    def json(self, method, path, fields=None):
        status, body = self.request(method, path, fields)
        if status < 200 or status >= 300:
            raise RuntimeError(f"{method} {path}: HTTP {status}: {body[:200]!r}")
        return json.loads(body)

    def login(self, username, password):
        self.json("POST", "/api/login", {"username": username, "password": password})

    def logout(self):
        self.request("POST", "/api/logout")


def load_credentials():
    try:
        users = json.loads(CREDENTIALS.read_text())
        if set(users) == {ADMIN, *OTHER_ACCOUNTS} and all(isinstance(value, str) for value in users.values()):
            return users
    except (OSError, ValueError, TypeError):
        pass

    users = {name: secrets.token_urlsafe(24) for name in [ADMIN, *OTHER_ACCOUNTS]}
    CREDENTIALS.parent.mkdir(parents=True, exist_ok=True)
    temporary = CREDENTIALS.with_suffix(".tmp")
    temporary.write_text(json.dumps(users))
    temporary.chmod(0o600)
    temporary.replace(CREDENTIALS)
    return users


def profile_value():
    value = os.environ.get("FLAG", "admin_bot: the best pictures are made of triangles.")
    if not value or len(value.encode("utf-8")) > 127:
        logging.error("FLAG is empty or too long for one profile string; using the default note")
        return "admin_bot: the best pictures are made of triangles."
    return value


def wait_for_api():
    while True:
        try:
            status, _ = ApiClient().request("GET", "/api/health")
            if status == 200:
                return
        except (OSError, urllib.error.URLError):
            pass
        time.sleep(3)


def provision_account(username, password, value):
    client = ApiClient()
    status, _ = client.request("POST", "/api/register", {"username": username, "password": password})
    if status not in (201, 409):
        raise RuntimeError(f"could not register {username}: HTTP {status}")

    client = ApiClient()
    client.login(username, password)
    strings = client.json("GET", "/api/profile/metadata")
    if value not in strings:
        client.json("POST", "/api/profile/metadata", {"value": value})
    client.logout()
    return client


def sleep_until(when):
    while True:
        remaining = when - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(remaining, 1.0))


def visit_site(client, seconds, interval=12):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        client.json("GET", "/api/sessions")
        time.sleep(min(interval, max(0.0, until - time.monotonic())))


def run_admin_cycle(credentials):
    cycle_start = time.monotonic()
    admin = ApiClient()
    admin.login(ADMIN, credentials[ADMIN])
    logging.info("admin_bot logged in")
    try:
        visit_site(admin, ADMIN_ONLINE_SECONDS)
    finally:
        admin.logout()
        logging.info("admin_bot logged out")

    sleep_until(cycle_start + ADMIN_CYCLE_SECONDS)


def run_visitor(username, password, client):
    while True:
        try:
            if random.random() < VISITOR_DISCONNECT_CHANCE:
                pause = random.uniform(VISITOR_DISCONNECT_MIN_SECONDS, VISITOR_DISCONNECT_MAX_SECONDS)
                logging.info("%s temporarily disconnected for %.0f seconds", username, pause)
                time.sleep(pause)
            else:
                time.sleep(random.uniform(VISITOR_PING_MIN_SECONDS, VISITOR_PING_MAX_SECONDS))

            if client is None:
                client = ApiClient()
                client.login(username, password)
                logging.info("%s logged in", username)

            status, _ = client.request("GET", "/api/sessions")
            if status == 401:
                logging.info("%s session expired; reconnecting", username)
                client = None
                continue
            if status != 200:
                raise RuntimeError(f"GET /api/sessions: HTTP {status}")
        except (OSError, RuntimeError, urllib.error.URLError, ValueError) as error:
            logging.warning("%s background activity failed: %s", username, error)
            client = None
            time.sleep(5)


def main():
    wait_for_api()
    credentials = load_credentials()
    admin_setup = provision_account(ADMIN, credentials[ADMIN], profile_value())
    admin_setup.logout()
    visitor_clients = {
        username: provision_account(username, credentials[username], value)
        for username, value in OTHER_ACCOUNTS.items()
    }
    logging.info("background accounts are ready")

    for username in OTHER_ACCOUNTS:
        thread = threading.Thread(
            target=run_visitor,
            args=(username, credentials[username], visitor_clients[username]),
            name=f"visitor-{username}",
            daemon=True,
        )
        thread.start()

    while True:
        try:
            run_admin_cycle(credentials)
        except (OSError, RuntimeError, ValueError, urllib.error.URLError) as error:
            logging.warning("background activity failed: %s", error)
            time.sleep(5)


if __name__ == "__main__":
    main()
