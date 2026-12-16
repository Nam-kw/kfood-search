from __future__ import annotations

import importlib.util
import json
from pathlib import Path

import pytest

_spec = importlib.util.spec_from_file_location(
    "deal_alerts", Path(__file__).resolve().parents[1] / "scripts" / "deal_alerts.py"
)
deal_alerts = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(deal_alerts)

SHOPS = {"1004": {"name": "1004 Gourmet"}}


def _item(rid: str, p: float, a: str = "in_stock", cp: float | None = 20.0, **extra):
    item = {"rid": rid, "s": "1004", "n": f"name {rid}", "p": p, "ps": "valid", "a": a,
            "u": f"https://1004gourmet.com/products/{rid}?variant=1"}
    if cp:
        item["cp"] = cp
    item.update(extra)
    return item


def test_only_new_or_cheaper_in_stock_deals() -> None:
    previous = {"items": [_item("same", 10), _item("cheaper", 12), _item("dearer", 8)]}
    current = {"items": [
        _item("same", 10), _item("cheaper", 9), _item("dearer", 9),
        _item("brand-new", 15), _item("sold-out", 5, a="out_of_stock"),
        {"rid": "no-price", "s": "1004", "n": "x", "p": None, "ps": "missing", "a": "in_stock", "u": "u"},
    ]}
    found = [item["rid"] for item in deal_alerts.new_deals(previous, current)]
    # 할인 폭 큰 순서: cheaper(55%) > brand-new(25%)
    assert found == ["cheaper", "brand-new"]


def test_message_escapes_html_and_caps_lines() -> None:
    deals = [_item(f"r{index}", 5) for index in range(40)]
    deals[0]["n"] = "<b>bad</b> & co"
    text = deal_alerts.format_message(deals, SHOPS)
    assert "&lt;b&gt;bad&lt;/b&gt; &amp; co" in text
    assert text.count("• ") == deal_alerts.MAX_LINES
    assert "…외 25개" in text
    assert len(text) < 4096


def _write(path: Path, payload) -> Path:
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_first_run_and_missing_secrets_send_nothing(tmp_path, monkeypatch, capsys) -> None:
    current = _write(tmp_path / "cur.json", {"shops": SHOPS, "items": [_item("a", 5)]})
    sent = []
    monkeypatch.setattr(deal_alerts, "send", lambda *args: sent.append(args))

    # 어제 파일이 없으면(처음 실행) 보내지 않는다.
    assert deal_alerts.main(["--previous", str(tmp_path / "none.json"), "--current", str(current)]) == 0
    previous = _write(tmp_path / "prev.json", {"items": []})
    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    assert deal_alerts.main(["--previous", str(previous), "--current", str(current)]) == 0
    assert sent == []
    assert "설정" in capsys.readouterr().out

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:secret")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "@channel")
    assert deal_alerts.main(["--previous", str(previous), "--current", str(current)]) == 0
    assert len(sent) == 1 and sent[0][0] == "123:secret" and sent[0][1] == "@channel"
    assert "secret" not in capsys.readouterr().out


def test_send_error_hides_token(monkeypatch) -> None:
    import io
    import urllib.error

    def fail(*args, **kwargs):
        raise urllib.error.HTTPError(
            "https://api.telegram.org/bot123:secret/sendMessage", 401, "Unauthorized", {},
            io.BytesIO(b'{"ok":false,"description":"Unauthorized"}'),
        )

    monkeypatch.setattr(deal_alerts.urllib.request, "urlopen", fail)
    with pytest.raises(SystemExit) as error:
        deal_alerts.send("123:secret", "@c", "hi")
    assert "HTTP 401" in str(error.value)
    assert "secret" not in str(error.value)
