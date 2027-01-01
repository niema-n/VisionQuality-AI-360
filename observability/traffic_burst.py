"""Qualification traffic for L16.1 (run inside the isolated gateway namespace: net4.py run observability/traffic_burst.py).

Generates security-relevant events with a NON-EXISTENT account and unauthenticated requests only, so no real account
is locked or touched: 12 failed logins (VQLoginFailureBurst needs >= 10 in 5 minutes) and 25 anonymous 401 requests.
"""
# ruff: noqa: E501
import sys

sys.path.insert(0, "/g")
from gw import call  # noqa: E402

codes = []
for _ in range(12):
    status, _, _ = call("POST", "/ms07/v1/auth/login", {"username": "vq-nobody-qualification", "password": "x" * 16, "audience": "vq360-ms01"})
    codes.append(status)
anon = [call("GET", "/ms01/v1/inspections")[0] for _ in range(25)]
print({"failed_login_statuses": sorted(set(codes)), "anonymous_statuses": sorted(set(anon))})
