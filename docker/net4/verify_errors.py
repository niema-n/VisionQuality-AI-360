"""DEP.3C.B: controlled inference errors (undecodable, wrong type, unknown product) in the isolated stack; prints the HTTP statuses."""
# ruff: noqa: E501

import sys
import uuid

sys.path.insert(0, "/g")
from gw import call, login  # noqa: E402

operator = login("operator", "ms01")
out = {}
for name, product, data, ctype in (("garbage_png", "bottle", b"not an image" * 40, "image/png"), ("wrong_type", "bottle", b"x" * 100, "text/plain"),
                                    ("unknown_product", "washer", b"x" * 100, "image/png")):
    status, _b, _h = call("POST", f"/ms01/v1/inspections?product={product}&source=operational", raw=data, token=operator, headers={"Content-Type": ctype, "Idempotency-Key": str(uuid.uuid4())})
    out[name] = status
print(out)
