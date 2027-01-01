"""DEP.3C.C: one inspection request through the gateway, printing status and error code (dependency-outage checks)."""
# ruff: noqa: E501

import sys
import uuid

sys.path.insert(0, "/g")
import io

from gw import call, login  # noqa: E402
from PIL import Image

image = Image.open("/ds/bottle/test/good/000.png").convert("RGB")
image.putpixel((0, 0), (uuid.uuid4().int % 250, 3, 4))  # a new operational image (evaluation images are refused)
buffer = io.BytesIO()
image.save(buffer, format="PNG")
data = buffer.getvalue()
token = login("operator", "ms01")
status, body, _h = call("POST", "/ms01/v1/inspections?product=bottle&source=operational", raw=data, token=token, headers={"Content-Type": "image/png", "Idempotency-Key": str(uuid.uuid4())})
print({"status": status, "code": body.get("code") if isinstance(body, dict) else str(body)[:80]})
