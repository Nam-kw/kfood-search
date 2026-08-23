# 카테고리 베타 공개 + 신고 운영 계획 (2026-08-23)

분류 규칙 개발은 1D.3 에서 종료했다. 독립 holdout 채점 결과:

```
high        160/173  92.49%      전체 카탈로그의 64.0%
medium       70/80   87.50%                     19.9%
high+medium 230/253  90.91%                     83.9%   ← 자동 적용 후보
전체                 85.14%
review        0/20                              13.7%
```

**precision 은 표본 297행 기준, coverage 는 전체 4,909개 기준이다.** 섞지 않는다.

## 화면 규칙 — 혼재 없음

```
1  override 있음        승인된 개별 수정
2  high · medium        신규 15종      4,118 (83.9%)
3  low · review         other         791 (16.1%)
```

기존 12종은 화면에서 사라진다. 상품별 '검토 중' 표시는 하지 않고,
카테고리 화면에 안내 한 줄만 둔다.

> 카테고리 분류를 개선하고 있어요. 잘못된 분류는 상품 카드에서 알려주세요.

기존 `category_ids` 는 `data/` 에 그대로 남는다 — 롤백의 근거다.

## 계약

```
 1  rate limit  reporter_hash = HMAC(secret, 날짜 + IP)
                dedupe_key    = reporter_hash + rid + issue_type
                둘을 합치면 IP 기준 시간당 건수를 셀 수 없다
 2  rid         문자열을 파싱하지 않는다. 현재 상품 데이터에서 exact lookup 해
                shop · source_product_id 를 다시 읽는다. 없으면 승인 거부
 3  override    문자열 결합 키를 쓰지 않는다. { shop: { source_product_id: {...} } }
 4  저장        CAS·flock·atomic replace 는 scraper/atomic_json.py 공용 유틸
                카테고리가 이미지 도메인에 의존하지 않는다
 5  일일 실행    수집 → classified 재생성 → overrides 적용 → public/data 재생성
                --check 가 재현성을 검사한다. 어긋나면 비영 종료
 6  신고 상태    new → accepted_pending_apply → applied
                main 병합·배포 전에는 applied 로 표시하지 않는다. 재실행 안전
 7  PR 4        임시 Worker 에서 전체 검증 후 삭제하고 나서 병합
                공식 도메인과 시험 도메인이 같은 Worker 라 브랜치 배포가
                공식 사이트를 바꾼 전례가 있다
 8  non_halal   category override 와 분리한다. 처리·저장·긴급 알림 계약이
                갖춰지기 전에는 초기 폼에 노출하지 않는다
 9  Origin      정확한 allowlist. 부분 일치 금지
                page_url 은 동일 출처의 경로만 보존한다
10  D1 인덱스    status · created_at · reporter_hash 를 마이그레이션에 포함
```

## 저장 위치

```
data/classified.json          커밋. 최소 필드만 (441 KB · gzip 25 KB)
                              evidence 를 넣으면 3.8 MB — 넣지 않는다
                              상세는 scripts/category_dry_run.py --report 가 out/ 에
data/category-overrides.json  커밋. 승인된 개별 수정
                              적용 순서: override > high·medium > other
Cloudflare D1                 들어온 신고. 커밋하지 않는 외부 입력
                              중복·유형 집계에 SQL 이 필요하다
```

## Worker 분리

```
korea-in-uae            본 사이트. D1 바인딩 없음. 번들 불변
korea-in-uae-feedback   신규. 신고 API · D1 · Turnstile · rate limit
```

신고 Worker 장애나 공격이 본 사이트에 닿지 않는다.

## PR 계획

```
PR 1  shadow 분류                     완료 (839db10 · bae20f2)
PR 2  feedback Worker + D1 + 운영 명령  완료 (5a2d52e · 312d1d4)
PR 3  override 적용 + 신고 화면 + E2E    스위치 뒤. 기본 OFF
PR 4  베타 공개                        스위치를 켜고 도메인을 붙인다
```

## PR 3 이 검증한 범위 — 정확히

```
전체 흐름   로컬 E2E 만       wrangler dev + 로컬 D1 + Turnstile 테스트 키
원격        D1 마이그레이션까지  2회 실행 안전 · 인덱스 4개 · 행 0
검증 안 됨   배포된 feedback Worker 와 원격 D1 바인딩
```

**마지막 줄이 PR 4 의 첫 단계다.** 순서를 못 박는다.

### preview 구간 — 테스트 키로만

```
1  wrangler deploy -e preview        env.preview 만 workers_dev 가 켜져 있다
2  로컬 브라우저 → preview Worker → 원격 D1 왕복
   Cloudflare 공식 테스트 sitekey/secret 을 쓴다. production 키를 쓰지 않는다
3  신고 저장 · 중복 차단 · 승인 · override · 재생성 확인
4  시험 행 삭제 확인 (D1 에서 지우고 0건을 눈으로 본다)
```

### production 구간 — 여기서부터 실제 키

```
5  production Turnstile 생성 · production secret 설정
   preview 와 키·secret 을 섞지 않는다
6  production feedback Worker 배포. 신고 UI 는 아직 OFF
7  마지막에만 베타 카테고리와 신고 링크를 켠다
8  실제 토큰으로 신고 1건 성공 · 같은 토큰 재사용이 거부되는지 확인
9  실패하면 스위치 OFF 로 즉시 복구
```

**8 번은 자동 테스트로 대체되지 않는다.** 진짜 Turnstile 토큰은 브라우저에서
위젯이 렌더돼야 나온다. curl 로는 실패 경로만 확인할 수 있다.

### Turnstile 검증 계약

```
action      product_report — 위젯이 설정하고 서버가 대조한다
hostname    production 은 korea-in-uae.com 만. localhost 를 넣지 않는다
            www 에서 실제로 렌더되면 그때 추가한다
            허용 목록이 비어 있으면 통과시키지 않는다 (fail-closed)
토큰 길이    2,048자 상한
siteverify  5초 제한 · HTTP 오류 · JSON 오류 전부 실패로 본다
재시도      요청이 실패하면 토큰을 지우고 turnstile.reset(widgetId)
            소모된 토큰을 다시 보내지 않는다
```

## 롤백

```
1  개별 수정   overrides 에서 한 줄 제거 → 재생성 · 재배포
2  베타 전체   --beta-categories 를 빼고 재생성 → 기존 12종으로 즉시 복귀
3  신고 중단   feedback 도메인 분리 → 본 사이트 무영향
4  배포        wrangler rollback <version-id>   (2026-08-21 실측 검증)
```

2 와 3 이 독립적이다. 분류가 문제면 신고를 유지한 채 분류만 되돌리고,
신고가 공격받으면 분류를 유지한 채 신고만 끈다.

## 검토 주기

```
일반 신고    첫 달 매주 (0건이어도 절차를 돈다)
            이후 월 1회, 또는 미처리 10건 이상이면 즉시
non_halal   최소 매일. 별도 큐 · 별도 명령
```

## 라이브 전환 전 검증

```
□ 본 사이트 dist/server 크기 — 증가분 50 KB 이내
□ wrangler tail 로 exceededCpu 0
□ feedback Worker 중지 상태에서 본 사이트 smoke 통과
□ D1 마이그레이션 2회 연속 실행 안전
□ 신고 → 조회 → 승인 → override → 재생성 → 화면 반영 전 구간
□ 승인 시 rid 재조회가 없는 상품을 거부
□ 스위치 off 재생성이 기존 화면과 바이트 단위로 같은지
□ pytest · 뮤테이션 · typecheck · build · e2e
```
