# ruff: noqa: E501
"""L16.F.B: the PDF reader sandbox separates 'invalid document' from 'out of budget', logs without the document text and holds under bounded load."""
import io
import logging
import subprocess
import threading
import time

import pytest
from pypdf import PdfWriter
from pypdf.generic import DecodedStreamObject, DictionaryObject, NameObject

from ms06_assistant import attachments
from ms06_assistant.contracts import Problem


def pdf_bytes(text=b"Calibration 42"):
    writer = PdfWriter()
    page = writer.add_blank_page(width=400, height=400)
    font = DictionaryObject({NameObject("/Type"): NameObject("/Font"), NameObject("/Subtype"): NameObject("/Type1"), NameObject("/BaseFont"): NameObject("/Helvetica")})
    page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})})
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 25 350 Td (" + text + b") Tj ET")
    page[NameObject("/Contents")] = stream
    data = io.BytesIO()
    writer.write(data)
    return data.getvalue()


def completed(code, stderr=b"", stdout=b""):
    return subprocess.CompletedProcess(["x"], code, stdout=stdout, stderr=stderr)


def test_a_valid_pdf_is_read():
    assert attachments.extract_pdf(pdf_bytes()) == "Calibration 42"


def test_timeout_is_a_busy_error_not_an_invalid_document(monkeypatch, caplog):
    def slow(*args, **kwargs):
        raise subprocess.TimeoutExpired("pdf_text", 5)

    monkeypatch.setattr(attachments.subprocess, "run", slow)
    with caplog.at_level(logging.WARNING, logger="ms06.documents"), pytest.raises(attachments.DocumentBusy):
        attachments.extract_pdf(pdf_bytes())
    assert "pdf_reader_timeout" in caplog.text


@pytest.mark.parametrize(("code", "stderr", "busy"), [
    (-24, b"", True),  # SIGXCPU: the 3 s CPU limit was hit
    (-9, b"", True),
    (1, b"Traceback...\nMemoryError\n", True),  # the 128 MiB address-space limit was hit
    (1, b"Traceback...\npypdf.errors.PdfReadError: EOF marker not found\n", False),  # a bad file
    (1, b"", False),  # encrypted document (the reader returns 1)
])
def test_failures_are_classified_and_logged_without_the_document_text(monkeypatch, caplog, code, stderr, busy):
    monkeypatch.setattr(attachments.subprocess, "run", lambda *a, **k: completed(code, stderr))
    with caplog.at_level(logging.WARNING, logger="ms06.documents"):
        expected = attachments.DocumentBusy if busy else subprocess.CalledProcessError
        with pytest.raises(expected):
            attachments.extract_pdf(pdf_bytes(b"SECRET-CONTENT"))
    assert "SECRET-CONTENT" not in caplog.text
    assert f"reason={'resource' if busy else 'invalid'}" in caplog.text


def attachment(raw):
    import base64
    from types import SimpleNamespace
    return SimpleNamespace(media_type="application/pdf", content_base64=base64.b64encode(raw).decode())


def test_busy_maps_to_503_and_invalid_to_422(monkeypatch):
    monkeypatch.setattr(attachments.subprocess, "run", lambda *a, **k: completed(-24))
    with pytest.raises(Problem) as busy:
        attachments.prepare(attachment(pdf_bytes()))
    assert (busy.value.status, busy.value.code) == (503, "document_busy")
    monkeypatch.setattr(attachments.subprocess, "run", lambda *a, **k: completed(1, b"pypdf.errors.PdfReadError: EOF marker not found\n"))
    with pytest.raises(Problem) as invalid:
        attachments.prepare(attachment(pdf_bytes()))
    assert (invalid.value.status, invalid.value.code) == (422, "unreadable_document")


def test_bounded_parallel_load_reads_every_document():
    """Four concurrent readers (the sub-process budgets are per call): all succeed, the slowest time is recorded for the report."""
    results, durations = [], []

    def read():
        started = time.perf_counter()
        results.append(attachments.extract_pdf(pdf_bytes()))
        durations.append(time.perf_counter() - started)

    threads = [threading.Thread(target=read) for _ in range(4)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(30)
    print("pdf reads under 4 parallel callers, max seconds:", round(max(durations), 2))
    assert results == ["Calibration 42"] * 4
    assert max(durations) < attachments.PDF_TIMEOUT_S
