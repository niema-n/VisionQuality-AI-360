# ruff: noqa: E501, E702, E701
"""L16.F.D probe run inside the main gateway namespace by docker/migration/qualify_main.py (simulation data only)."""

import base64
import json
import sys
import threading
import time

sys.path.insert(0, "/g")
from gw import call, login


def make_pdf(text):
    stream = f"BT /F1 14 Tf 30 350 Td ({text}) Tj ET".encode()
    objs = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 400 400] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n" % len(stream) + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = b"%PDF-1.4\n"
    offs = []
    for i, o in enumerate(objs, 1):
        offs.append(len(out))
        out += b"%d 0 obj\n" % i + o + b"\nendobj\n"
    x = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + b"".join(b"%010d 00000 n \n" % o for o in offs)
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)
    return out


users = ["quality", "admin", "quality", "admin"]
marks = ["ALPHA7431", "BRAVO8852", "CHARLIE2096", "DELTA5517"]
res = [None] * 4
conv = [None] * 4
toks = [login(u, "ms06") for u in users]
for i in range(4):
    s, c, _ = call("POST", "/ms06/v1/conversations", {"title": f"l16fd-pdf-{i}"}, token=toks[i])
    assert s == 201, s
    conv[i] = c["id"]


def one(i):
    pdf = make_pdf(f"Code du document : {marks[i]}")
    body = {
        "message": "Quel est le code du document joint ? Réponds uniquement par le code.",
        "attachment": {"media_type": "application/pdf", "content_base64": base64.b64encode(pdf).decode()},
    }
    t0 = time.perf_counter()
    s, a, _ = call("POST", f"/ms06/v1/conversations/{conv[i]}/turns", body, token=toks[i], timeout=300)
    ans = json.dumps(a, ensure_ascii=False)
    res[i] = {
        "user": users[i],
        "status": s,
        "latency_s": round(time.perf_counter() - t0, 1),
        "own_marker": marks[i] in ans,
        "foreign_marker": [m for j, m in enumerate(marks) if j != i and m in ans],
        "answer": str(a.get("answer") if isinstance(a, dict) else a)[:110],
    }


th = [threading.Thread(target=one, args=(i,)) for i in range(4)]
SEQ = len(sys.argv) > 1 and sys.argv[1] == "seq"
t0 = time.perf_counter()
if SEQ:
    for i in range(4):
        one(i)
else:
    [t.start() for t in th]
    [t.join() for t in th]
total = round(time.perf_counter() - t0, 1)
# isolation: each user reads own conversation; others get 404
iso = []
for i in range(4):
    so, bo, _ = call("GET", f"/ms06/v1/conversations/{conv[i]}", token=toks[i])
    other = call("GET", f"/ms06/v1/conversations/{conv[i]}", token=toks[(i + 1) % 4])[0]
    text = json.dumps(bo, ensure_ascii=False)
    iso.append(
        {
            "own_status": so,
            "other_user_status": other,
            "own_marker_in_history": marks[i] in text,
            "foreign_markers_in_history": [m for j, m in enumerate(marks) if j != i and m in text],
        }
    )
for i in range(4):
    call("DELETE", f"/ms06/v1/conversations/{conv[i]}", token=toks[i])
print(json.dumps({"total_s": total, "results": res, "isolation_own_other": iso}, ensure_ascii=False))
