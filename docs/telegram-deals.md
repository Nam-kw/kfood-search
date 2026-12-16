# 텔레그램 새 할인 알림

매일 수집·배포가 끝나면 `scripts/deal_alerts.py` 가 어제 배포본과 오늘의
`public/data/promotions.json` 을 비교해, 새로 생기거나 더 싸진 할인(재고 있음, 가격 확인됨)을
한 메시지로 텔레그램 채널에 올린다. 최대 15개를 할인 폭 순으로 싣고 나머지는 개수만 적는다.
새 할인이 없으면 보내지 않는다.

## 켜는 방법 (운영자가 직접, 한 번)

1. 텔레그램에서 `@BotFather` 와 대화해 `/newbot` 으로 봇을 만들고, 받은 토큰을 보관한다.
2. 텔레그램에서 공개 채널을 만든다(예: `@korea_in_uae_deals`).
3. 채널 설정 → 관리자 → 1번에서 만든 봇을 관리자로 추가한다(메시지 게시 권한만 있으면 된다).
4. GitHub 저장소 Settings → Secrets and variables → Actions → New repository secret 에서 두 개를 추가한다.
   - `TELEGRAM_BOT_TOKEN`: 1번의 토큰
   - `TELEGRAM_CHAT_ID`: 채널 주소(`@korea_in_uae_deals` 형태)
5. 다음 날 새벽 수집(02:17 UAE)부터 알림이 올라간다. 바로 보고 싶으면 Actions → Daily catalogue
   collection → Run workflow 로 한 번 돌린다(새 할인이 없으면 메시지가 없다).

비밀값이 없으면 단계가 "설정이 없어 보내지 않습니다"만 남기고 끝난다. 텔레그램이 실패해도
수집·배포는 영향을 받지 않는다(비차단 단계).

끄려면 두 비밀값 중 하나를 지우면 된다.

## 로컬에서 메시지만 확인

```
git show HEAD~1:public/data/promotions.json > /tmp/prev.json
python scripts/deal_alerts.py --previous /tmp/prev.json --dry-run
```
