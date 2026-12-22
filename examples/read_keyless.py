#!/usr/bin/env python3
"""Read a PDF's text with the free keyless Reader. Standard library only.

  python3 examples/read_keyless.py document.pdf
"""
import json, sys, urllib.error, urllib.request, uuid

URL = "https://pdfcog.com/api/v1/read"


def read(path: str) -> dict:
    b = uuid.uuid4().hex
    with open(path, "rb") as fh:
        body = (f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="document.pdf"\r\n'
                "Content-Type: application/pdf\r\n\r\n").encode() + fh.read() + f"\r\n--{b}--\r\n".encode()
    req = urllib.request.Request(URL, data=body, headers={"Content-Type": f"multipart/form-data; boundary={b}",
                                                          "User-Agent": "pdfcog-agent-toolkit-example"})
    try:
        return json.load(urllib.request.urlopen(req, timeout=60))
    except urllib.error.HTTPError as err:
        return {"error": err.code, "detail": err.read()[:300].decode("utf-8", "replace"),
                "retryAfter": err.headers.get("Retry-After")}


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    out = read(sys.argv[1])
    if "error" in out:
        sys.exit(f"Reader said HTTP {out['error']}: {out['detail']} (retry after {out['retryAfter']})")
    print(out["text"])
    if out["pages"] < out["pageCount"]:
        print(f"\n[read {out['pages']} of {out['pageCount']} pages: the free Reader stops at 5]", file=sys.stderr)
    if not out["textFound"]:
        print("\n[no text found: probably a scan; the Reader does not OCR]", file=sys.stderr)
