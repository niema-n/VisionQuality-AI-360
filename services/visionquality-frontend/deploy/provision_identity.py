"""Create the first administrator and the role accounts of a fresh MS07, idempotently.

Runs inside the MS07 api container. It reads a JSON document on stdin and never prints a credential.
"""

import json
import sys
from urllib.error import HTTPError
from urllib.request import Request, urlopen

from ms07_authentication.api.app import create_app
from ms07_authentication.domain.errors import Conflict

BASE = "http://127.0.0.1:8000"


def call(method, path, body=None, token=None):
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    request = Request(BASE + path, method=method, headers=headers, data=json.dumps(body).encode() if body else None)
    try:
        with urlopen(request, timeout=10) as response:
            return response.status, json.load(response) if response.headers.get("content-length") != "0" else None
    except HTTPError as error:
        return error.code, None


plan = json.load(sys.stdin)
admin = plan["admin"]
try:
    create_app().state.authentication.bootstrap_admin(admin["username"], admin["password"])
    print("administrator: created")
except Conflict:
    print("administrator: already initialized")
status, pair = call("POST", "/v1/auth/login", {"username": admin["username"], "password": admin["password"]})
if status != 200:
    sys.exit("administrator login refused: the stored password does not match this database")
token = pair["access_token"]
_, existing = call("GET", "/v1/users?limit=100", token=token)
known = {account["username"]: account for account in existing}
for user in plan["users"]:
    if user["username"] in known:
        account = known[user["username"]]
        outcome = "exists"
    else:
        status, account = call("POST", "/v1/users", {"username": user["username"], "password": user["password"]}, token)
        if status != 201:
            sys.exit(f"user {user['username']}: creation refused ({status})")
        outcome = "created"
    if account["role"] != user["role"]:
        status, _ = call("PUT", f"/v1/users/{account['id']}/role", {"role": user["role"]}, token)
        if status != 200:
            sys.exit(f"user {user['username']}: role change refused ({status})")
        outcome += f", role {user['role']}"
    print(f"{user['username']}: {outcome}")
