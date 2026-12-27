"""The container's health: the supervisor answers /healthz on port 9000."""

import sys
import urllib.request

try:
    with urllib.request.urlopen("http://127.0.0.1:9000/healthz", timeout=3) as response:
        sys.exit(0 if response.status == 200 else 1)
except OSError:
    sys.exit(1)
