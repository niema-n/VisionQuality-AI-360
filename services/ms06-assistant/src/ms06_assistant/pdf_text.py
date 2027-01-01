"""Extract text from up to four PDF pages in a resource-limited process."""

import io
import os
import sys

from pypdf import PdfReader


def main():
    if os.name == "posix":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (128 * 1024**2, 128 * 1024**2))
        resource.setrlimit(resource.RLIMIT_CPU, (3, 4))
    reader = PdfReader(io.BytesIO(sys.stdin.buffer.read(256 * 1024 + 1)), strict=True)
    if reader.is_encrypted:
        return 1
    output = []
    remaining = 5000
    for page in reader.pages[:4]:
        text = page.extract_text()[:remaining]
        output.append(text)
        remaining -= len(text)
        if not remaining:
            break
    sys.stdout.write("\n".join(output))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
