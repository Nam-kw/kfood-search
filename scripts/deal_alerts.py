"""새 할인 상품을 텔레그램 채널에 알린다.

매일 수집·배포가 끝난 뒤 한 번 돈다. 어제 커밋의 promotions.json 과 오늘 것을
비교해 새로 생긴 할인(또는 더 내려간 할인가)만 모아 한 메시지로 보낸다.

- 비밀값은 환경변수로만 받는다: TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID.
  둘 중 하나라도 없으면 아무것도 보내지 않고 조용히 끝난다(설정 전 상태).
- 비교할 어제 파일이 없으면 보내지 않는다. 처음 켠 날 할인 160여 개가
  한꺼번에 쏟아지지 않게 하기 위해서다.
- 토큰은 어떤 출력에도 찍지 않는다.
- 실패해도 수집·배포에는 영향이 없다(워크플로가 비차단으로 부른다).

사용:
  python scripts/deal_alerts.py --previous prev.json --current public/data/promotions.json [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from html import escape
from pathlib import Path
from typing import Any, Dict, List

SITE_DEALS_URL = "https://korea-in-uae.com/category?promo=1"
MAX_LINES = 15
# 텔레그램 메시지 한도는 4096자다. 여유를 둔다.
MAX_CHARS = 3800


def _load(path: Path | None) -> Dict[str, Any] | None:
    if path is None or not path.exists() or path.stat().st_size == 0:
        return None
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError:
        return None
    return payload if isinstance(payload, dict) else None


def _is_alertable(item: Dict[str, Any]) -> bool:
    return (
        item.get("a") == "in_stock"
        and item.get("ps") == "valid"
        and isinstance(item.get("p"), (int, float))
        and item["p"] > 0
    )


def new_deals(previous: Dict[str, Any], current: Dict[str, Any]) -> List[Dict[str, Any]]:
    """어제 없던 할인, 또는 어제보다 값이 내려간 할인. 재고·가격이 확실한 것만."""
    before = {item["rid"]: item for item in previous.get("items", []) if "rid" in item}
    found = []
    for item in current.get("items", []):
        if not _is_alertable(item):
            continue
        old = before.get(item["rid"])
        if old is None or not _is_alertable(old) or item["p"] < old["p"]:
            found.append(item)

    def saving(item: Dict[str, Any]) -> float:
        compare = item.get("cp") or 0
        return (compare - item["p"]) / compare if compare > item["p"] else 0.0

    # 할인 폭이 큰 것부터. 같으면 싼 것, 그다음 id 로 순서를 고정한다.
    return sorted(found, key=lambda item: (-saving(item), item["p"], item["rid"]))


def format_message(deals: List[Dict[str, Any]], shops: Dict[str, Any]) -> str:
    lines = [f"<b>오늘 새로 올라온 한인마트 할인 {len(deals)}개</b>", ""]
    for item in deals[:MAX_LINES]:
        name = (item.get("ln") or {}).get("ko") or item.get("n", "")
        shop = shops.get(item["s"], {}).get("name", item["s"])
        price = f"AED {item['p']:.2f}"
        if item.get("cp") and item["cp"] > item["p"]:
            price += f" (원래 {item['cp']:.2f})"
        line = f'• <a href="{escape(item["u"], quote=True)}">{escape(name)}</a> · {escape(shop)} · {price}'
        if len("\n".join(lines + [line])) > MAX_CHARS - 200:
            break
        lines.append(line)
    shown = len(lines) - 2
    if len(deals) > shown:
        lines.append(f"…외 {len(deals) - shown}개")
    lines += ["", f'<a href="{SITE_DEALS_URL}">할인 상품 전체 보기</a>']
    return "\n".join(lines)


def send(token: str, chat_id: str, text: str) -> None:
    body = urllib.parse.urlencode({
        "chat_id": chat_id,
        "text": text,
        "parse_mode": "HTML",
        "disable_web_page_preview": "true",
    }).encode()
    request = urllib.request.Request(
        f"https://api.telegram.org/bot{token}/sendMessage", data=body, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=20) as response:
            result = json.loads(response.read().decode())
    except urllib.error.HTTPError as error:
        # 주소에 토큰이 들어 있어 예외 문자열을 그대로 찍지 않는다.
        detail = error.read().decode(errors="replace")[:300]
        raise SystemExit(f"텔레그램 전송 실패: HTTP {error.code} {detail}") from None
    except urllib.error.URLError as error:
        raise SystemExit(f"텔레그램 연결 실패: {error.reason}") from None
    if not result.get("ok"):
        raise SystemExit(f"텔레그램 전송 실패: {result.get('description', 'unknown')}")


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--previous", type=Path, help="어제 promotions.json (없으면 보내지 않음)")
    parser.add_argument("--current", type=Path, default=Path("public/data/promotions.json"))
    parser.add_argument("--dry-run", action="store_true", help="보내지 않고 메시지만 출력")
    args = parser.parse_args(argv)

    previous = _load(args.previous)
    current = _load(args.current)
    if current is None:
        print("오늘 할인 파일이 없어 알림을 건너뜁니다.")
        return 0
    if previous is None:
        print("비교할 어제 할인 파일이 없어 알림을 건너뜁니다(처음 실행).")
        return 0

    deals = new_deals(previous, current)
    if not deals:
        print("새 할인이 없어 알림을 보내지 않습니다.")
        return 0
    text = format_message(deals, current.get("shops", {}))

    if args.dry_run:
        print(text)
        return 0
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print(f"새 할인 {len(deals)}개가 있지만 텔레그램 설정(TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID)이 없어 보내지 않습니다.")
        return 0
    send(token, chat_id, text)
    print(f"텔레그램에 새 할인 {len(deals)}개를 알렸습니다.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
