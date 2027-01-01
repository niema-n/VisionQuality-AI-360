"""Print the HTTP status of the unauthenticated /metrics endpoint of the service this script runs in (stdin, in CI).

Expected: 404 (endpoint disabled, no scrape token configured) or 401 (token required); anything else fails the smoke.
"""

import urllib.error
import urllib.request

try:
    status = urllib.request.urlopen("http://127.0.0.1:8000/metrics", timeout=5).status  # noqa: S310
except urllib.error.HTTPError as error:
    status = error.code
print(status)
