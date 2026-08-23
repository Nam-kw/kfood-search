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
PR 1  shadow 분류                    화면 변경 없음 · 위험 낮음   ← 이번 범위
PR 2  feedback Worker + D1 + 운영 명령  본 사이트 무변경 · 비공개
PR 3  end-to-end 비공개 시험           커밋 없음. 검증만
PR 4  베타 공개                       임시 Worker 검증 후 병합 · 위험 높음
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
