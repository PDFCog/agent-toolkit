"""Regression checks from QA round 2 on PR 104 (the pdfcog command).

Each test names what went wrong at d7bcfa7. They run against the same fake API as test_cli.py.
"""
from __future__ import annotations

import json

from test_cli import KEY, PDF, api, failed, ok, run  # noqa: F401  (api is the fixture)


def test_a_mistyped_step_does_not_echo_its_password(api, tmp_path):
    # Was: "Step 'protect:password=steppw99,bad': write arguments as key=value ..." on stderr.
    (tmp_path / "a.pdf").write_bytes(PDF)
    code, _, err = run("pipeline", "a.pdf", "--step", "protect:password=steppw99,bad")
    assert code == 2 and "steppw99" not in err


def test_a_password_with_a_quote_or_backslash_is_masked_in_json_output(api, tmp_path):
    # Was: JSON escaping turned pa"ss\word1 into pa\"ss\\word1, which the text replace did not find.
    (tmp_path / "a.pdf").write_bytes(PDF)
    secret = 'pa"ss\\word1'
    api.override["/api/v1/pdf/protect"] = (422, {"error": f"Bad password {secret} given.", "code": "invalid_password"})
    code, _, err = run("protect", "a.pdf", "--password", secret)
    assert code == 1
    message = json.loads(err)["error"]["message"]
    assert secret not in message and "word1" not in message


def test_masking_a_password_does_not_damage_the_result(api, tmp_path):
    # Was: --password name printed {"url": ..., "***": "protect.pdf"}; --password protect.pdf hid the link itself.
    (tmp_path / "a.pdf").write_bytes(PDF)
    res = ok("protect", "a.pdf", "--password", "name")
    assert res["name"] == "protect.pdf" and res["url"].endswith("/files/protect.pdf")
    res = ok("protect", "a.pdf", "--password", "protect.pdf")
    assert res["url"].endswith("/files/protect.pdf")


def test_a_step_password_is_sent_as_typed(api, tmp_path):
    # Was: key=value read 1e3 as the number 1000.0 and 0.50 as 0.5, so the file got another password.
    (tmp_path / "a.pdf").write_bytes(PDF)
    for typed in ("1e3", "0.50", "12345678901234567890", "true"):
        ok("pipeline", "a.pdf", "--step", f"protect:password={typed}", "--run")
        sent = [c for c in api.calls if c["path"] == "/api/v1/pdf/protect"][-1]["json"]["password"]
        assert sent == typed, f"typed {typed!r}, sent {sent!r}"


def test_pipeline_exit_codes_and_hints_match_single_operations(api, tmp_path, monkeypatch):
    (tmp_path / "a.pdf").write_bytes(PDF)
    # A step refused for the plan's quota: exit 4, as for the same refusal of one operation (was 1).
    api.override["/api/v1/pdf/repair"] = (402, {"error": "Monthly quota used up.", "code": "quota_exceeded"})
    assert failed("repair", "a.pdf")[0] == 4
    assert failed("pipeline", "a.pdf", "--step", "repair", "--run")[0] == 4
    # A refused key: the hint is for the command, not for an MCP connector (was "Reconnect the connector ...").
    monkeypatch.setenv("PDFCOG_API_KEY", "pdfcog_live_revokedrevokedrevoked")
    code, err = failed("pipeline", "a.pdf", "--step", "repair", "--run")
    assert code == 3 and "connector" not in err.get("hint", "") and "pdfcog login" in err.get("hint", "")
    # A dry run with a refused key must not answer ok with exit 0 (was {"ok": true, "requestsLeft": null}).
    code, out, _ = run("pipeline", "a.pdf", "--step", "repair")
    assert code == 3 and not out.strip()


def test_a_dry_run_says_when_pdfcog_cannot_be_reached(api, tmp_path, monkeypatch):
    # Was: exit 0 and {"ok": true, "requestsLeft": null} with nothing listening.
    (tmp_path / "a.pdf").write_bytes(PDF)
    monkeypatch.setenv("PDFCOG_BASE_URL", "http://127.0.0.1:9")
    code, out, _ = run("pipeline", "a.pdf", "--step", "repair")
    assert code == 5 and not out.strip()
