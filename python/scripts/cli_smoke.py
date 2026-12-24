#!/usr/bin/env python3
"""Smoke test of the pdfcog command against a real PDFCog API (live, or a local stack).

    PDFCOG_API_KEY=... python3 scripts/cli_smoke.py                 # against https://api.pdfcog.com
    PDFCOG_API_KEY=... PDFCOG_BASE_URL=http://127.0.0.1:9500 python3 scripts/cli_smoke.py --local
    node ../../server/scripts/cli-smoke-local.mjs                   # starts a local stack, then runs this

Runs the command as a subprocess, the way a person or an agent would. It never prints the key and
checks that no output holds it. --local leaves out operations that need the worker's PDF engines
(qpdf, Chromium, OCR), which a bare checkout does not have. Each operation call uses one request:
about 8 on a live plan, so run it with a test key.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = "https://pdfcog.com/samples/invoices/eu-invoice.pdf"
KEY = os.environ.get("PDFCOG_API_KEY", "")
LOCAL = "--local" in sys.argv
results = []

INVOICE = {
    "number": "INV-2026-001", "issueDate": "2026-12-01", "dueDate": "2026-12-31", "currency": "EUR", "buyerReference": "04011000-12345-06",
    "seller": {"name": "Seller GmbH", "vatId": "DE123456789", "address": {"line1": "Hauptstr. 1", "city": "Berlin", "postalCode": "10115", "country": "DE"},
               "contact": {"name": "A. Seller", "phone": "+49 30 1234567", "email": "billing@seller.example"}},
    "buyer": {"name": "Buyer AG", "address": {"line1": "Marktplatz 2", "city": "Hamburg", "postalCode": "20095", "country": "DE"}},
    "lines": [{"description": "Consulting", "quantity": 10, "unit": "HUR", "unitPrice": 100, "vatRate": 19, "vatCategory": "S"}],
    "payment": {"means": "58", "iban": "DE89370400440532013000"},
}


def pdfcog(*args, stdin=None, env=None, tty_json=True):
    cmd = [sys.executable, "-m", "pdfcog", *args] + (["--json"] if tty_json else [])
    full_env = {**os.environ, "PYTHONPATH": str(ROOT / "src"), **(env or {})}
    done = subprocess.run(cmd, input=stdin, capture_output=True, text=True, env=full_env, timeout=400)
    if KEY and KEY in done.stdout + done.stderr:
        raise SystemExit(f"FAIL: the key was printed by: pdfcog {' '.join(args)}")
    return done


def check(name, condition, detail=""):
    results.append((name, bool(condition)))
    print(f"{'ok  ' if condition else 'FAIL'} {name}" + (f"  ({detail})" if detail and not condition else ""))


def data(done):
    try:
        return json.loads(done.stdout or "null")
    except ValueError:
        return None


def main() -> int:
    if not KEY:
        print("Set PDFCOG_API_KEY (a test key).", file=sys.stderr)
        return 2
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        os.chdir(work)
        private = {"PDFCOG_CONFIG_DIR": str(work / "config")}

        # Sign-in: no key, a wrong key, then the real key by stdin; the saved file is private.
        no_key = {**private, "PDFCOG_API_KEY": ""}
        done = pdfcog("status", env=no_key)
        check("status without a key exits 3", done.returncode == 3 and "no_api_key" in done.stderr, done.stderr)
        done = pdfcog("login", "--with-key", stdin="pdfcog_live_this_is_not_a_real_key_0000\n", env=no_key)
        check("login refuses a wrong key (exit 3, nothing saved)", done.returncode == 3 and not (work / "config").exists(), done.stderr)
        done = pdfcog("login", "--with-key", stdin=KEY + "\n", env=no_key)
        saved = work / "config" / "credentials.json"
        check("login saves the key", done.returncode == 0 and saved.exists() and (data(done) or {}).get("signedIn") is True, done.stderr)
        if os.name == "posix" and saved.exists():
            check("the saved key file is readable only by the user", oct(saved.stat().st_mode & 0o777) == "0o600")
        done = pdfcog("status", env=no_key)
        status = data(done) or {}
        check("status with the saved key", done.returncode == 0 and status.get("connected") is True and status.get("auth", {}).get("source") == "saved", done.stderr)
        print(f"     plan {status.get('plan')}, requests left {status.get('requestsLeft')}")
        check("logout removes it", pdfcog("logout", env=no_key).returncode == 0 and not saved.exists())

        check("usage", pdfcog("usage").returncode == 0)
        check("templates", pdfcog("templates").returncode == 0)
        check("ops lists operations", (data(pdfcog("ops")) or {}).get("count", 0) >= 55)
        check("plan", (data(pdfcog("plan", "read invoices into a spreadsheet")) or {}).get("matched") is True)
        check("explain", (data(pdfcog("explain", "no_text_layer")) or {}).get("nextCommand") == "pdfcog ocr")

        # A data operation with a local file, as JSON and as a multipart upload: the answers must match.
        (work / "note.txt").write_text("PDFCog command smoke test\n")
        a, b = pdfcog("hash", "note.txt"), pdfcog("hash", "note.txt", "--upload", "--algorithm", "sha256")
        ha, hb = data(a) or {}, data(b) or {}
        check("hash by JSON", a.returncode == 0 and ha.get("hash"), a.stderr)
        check("hash by multipart upload gives the same answer", b.returncode == 0 and hb.get("hash") == ha.get("hash"), b.stderr)
        c = pdfcog("hash", "-", "--name", "note.txt", stdin="PDFCog command smoke test\n")
        check("hash from stdin", c.returncode == 0 and (data(c) or {}).get("hash") == ha.get("hash"), c.stderr)

        # A file operation: link, then download with -o; an existing file is kept.
        done = pdfcog("barcode", "--text", "https://pdfcog.com", "--type", "qrcode", "-o", "code.png")
        check("barcode saved with -o", done.returncode == 0 and (work / "code.png").read_bytes()[:4] == b"\x89PNG" if (work / "code.png").exists() else False, done.stderr)
        done = pdfcog("barcode", "--text", "again", "-o", "code.png")
        check("an existing file is not overwritten (exit 2, no request)", done.returncode == 2 and "file_exists" in done.stderr)

        # E-invoice commands.
        (work / "invoice.json").write_text(json.dumps(INVOICE))
        done = pdfcog("einvoice", "validate", "invoice.json", "--profile", "xrechnung")
        check("einvoice validate answers with issues", done.returncode == 0 and isinstance((data(done) or {}).get("issues"), list), done.stderr or done.stdout[:300])
        done = pdfcog("einvoice", "create", "invoice.json", "--profile", "xrechnung", "--format", "json")
        created = data(done) or {}
        check("einvoice create answers (XML, or the rule issues)", done.returncode in (0, 1) and (created.get("xml") or "issues" in created or "invalid" in done.stderr or "issues" in done.stderr),
              done.stderr or done.stdout[:300])

        # Errors: an API refusal keeps stdout empty and gives JSON on stderr.
        done = pdfcog("barcode", "--text", "x", "--type", "ean13")
        err = (json.loads(done.stderr).get("error") if done.stderr.strip().startswith("{") else {}) or {}
        check("an API refusal is JSON on stderr with exit 1", done.returncode == 1 and done.stdout == "" and err.get("code") and err.get("status"), done.stderr)

        # Pipeline: a dry run uses nothing.
        done = pdfcog("pipeline", SAMPLE, "--step", "compress", "--step", "info")
        dry = data(done) or {}
        check("pipeline dry run", done.returncode == 0 and dry.get("dryRun") is True and dry.get("requests") == 2, done.stderr)

        if not LOCAL:
            done = pdfcog("info", SAMPLE)
            check("info on a link", done.returncode == 0 and (data(done) or {}).get("pages"), done.stderr)
            done = pdfcog("parse-document", SAMPLE, "--template-id", "invoice")
            check("parse-document reads the sample invoice", done.returncode == 0 and (data(done) or {}).get("checks", {}).get("passed") is True, done.stderr)
            done = pdfcog("compress", SAMPLE, "-o", "small.pdf")
            check("compress downloads a PDF", done.returncode == 0 and (work / "small.pdf").exists() and (work / "small.pdf").read_bytes()[:4] == b"%PDF", done.stderr)
            if (work / "small.pdf").exists():
                done = pdfcog("info", "small.pdf", "--upload")
                check("info on an uploaded local PDF", done.returncode == 0 and (data(done) or {}).get("pages"), done.stderr)
                done = pdfcog("pipeline", "small.pdf", "--step", "rotate:angle=90", "--step", "info", "--run")
                check("pipeline --run on a local file", done.returncode == 0 and (data(done) or {}).get("final", {}).get("kind") == "data", done.stderr)
    failed = [n for n, good in results if not good]
    print(f"\n{len(results) - len(failed)} of {len(results)} checks passed" + (f"; FAILED: {failed}" if failed else ""))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
