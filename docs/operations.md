# 운영·자동화 가이드

상태: GitHub 연결·workflow 활성, 14일 스파이크 1/14 성공
기준 범위: 실행 명령, 자동화, 신선도, 장애 대응, 14일 판정, 배포
마스터 문서: [living-product-spec.md](living-product-spec.md)

## 현재 상태

- 수집기 구현 완료
- 첫 전체 수집 완료
- Hanarum Mart 전체 카테고리 보정 후 218개 수집 확인
- 자동 테스트 31개 통과
- 비공개 저장소 `Nam-kw/kfood-search`의 `main`에 초기 프로젝트 푸시 완료
- GitHub Actions `Daily catalogue collection` 활성 상태 확인
- workflow는 필요한 범위에만 `contents: write`를 요청하며 저장소 기본 권한은 `read` 유지
- 2026-08-18 첫 수동 실행 성공, 데이터 커밋 `42451f8` 생성 확인
- 수집기 연락처는 공식 도메인 `https://korea-in-uae.com/`으로 설정
- Cloudflare Pages 미배포

## 로컬 실행

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# 전체 매장 수집
.venv/bin/python -m scraper.main --output data --public-output public/data

# 일부 매장 수집
.venv/bin/python -m scraper.main --shops 1004,asaks --output data

# 저장 데이터 검증
.venv/bin/python -m scraper.main --check --output data

# 카테고리 규칙 변경 후 재분류
.venv/bin/python -m scraper.main --reclassify --output data

# 가격 이력 기준선이 없을 때 현재 정상 데이터로 한 번만 생성
.venv/bin/python -m scraper.main --bootstrap-history --output data

# 대표 검색어 보고서 생성
.venv/bin/python -m scraper.search_eval

# 테스트
.venv/bin/pytest
```

## 자동 실행 활성화

`.github/workflows/scrape.yml`은 UAE 시간 오전 4시 17분경 실행하도록 작성되어 있습니다. GitHub 스케줄은 혼잡도에 따라 지연될 수 있습니다.

남은 운영 확인:

1. 다음 schedule 자동 실행 확인
2. 14일 동안 매장별 성공 횟수 기록

`KFOOD_BOT_CONTACT`는 공개 도메인 주소이므로 GitHub Secret이 아니라 workflow 환경값으로 관리합니다. 로컬에서 환경변수를 생략해도 같은 공식 도메인을 기본값으로 사용합니다.

workflow는 다음 순서로 동작합니다.

```text
코드 checkout
→ Python 설치
→ 의존성 설치
→ fixture 테스트
→ 6개 매장 수집·검증
→ 정상 데이터와 공개 인덱스 커밋
→ 일부 매장 실패 시 커밋 후 workflow 실패 표시
```

부분 실패 데이터를 먼저 커밋하는 이유는 정상 매장 갱신과 실패 매장의 stale 상태를 보존하기 위해서입니다.

수집 시작 시 가격 이력 기준선이 없으면 현재 정상 매장 파일로 자동 생성합니다. 이후에는 `rid`별 상태가 바뀐 상품만 월별 이벤트 로그에 기록합니다. 매장별 `shop_observation`이 함께 저장되므로 변경 없음과 수집 실패를 구분할 수 있습니다.

## 신선도

- `fresh`: 마지막 성공 후 36시간 이내
- `stale`: 36시간 초과, 이전 데이터 유지 및 경고 표시
- `unavailable`: 7일 이상 성공 없음, 공개 결과에서 제외

매장 하나가 unavailable이면 공개 카피에서 `6곳`을 제거하고 `UAE 한인마트를 한 번에 검색`처럼 바꿉니다.

## 장애 대응

### 한 매장 실패

1. 다른 매장 데이터는 정상 갱신됐는지 확인
2. `data/manifest.json`의 `last_error` 확인
3. 해당 매장의 마지막 정상 파일이 유지됐는지 확인
4. robots, HTTP 상태, 페이지 구조, 상품 수 급감을 순서대로 확인
5. fixture를 추가하거나 수정한 뒤 파서 변경
6. 해당 매장만 수동 실행

```bash
python -m scraper.main --shops hmart --verbose
```

### 상품 수 30% 이상 급감

- 실제 카탈로그 축소인지 페이지네이션·셀렉터 회귀인지 확인
- 검증을 우회해 새 파일을 덮어쓰지 않음
- 실제 축소가 확인되면 기준 데이터를 명시적으로 갱신
- 기존 정상 데이터가 없는 첫 실행은 매장별 `min_product_count` 하한으로 축소 수집을 차단

### Cafe24 카테고리 커버리지

- 설정한 실제 상품 카테고리와 추천·인기 집계 카테고리를 구분
- 핵심 카테고리 표본이 저장 데이터에 존재하는지 정기 점검
- 새로운 카테고리 발견 스캔은 매일 수집과 분리해 주 1회 또는 수동으로 실행
- Hanarum Mart는 현재 46개 실제 카테고리, 최소 상품 수 100개를 회귀 기준으로 사용

### 가격 성공률 95% 미만

- 매장별 가격 마크업 변경 확인
- 무료·선물 상품은 원문 근거 확인
- 가격 미공개 상품과 파싱 실패를 구분
- 큰 매장의 통합 성공률로 작은 매장 실패를 가리지 않음

### 전체 실행 실패

- GitHub Actions 로그와 마지막 run JSON 확인
- 네트워크 장애라면 재실행
- robots 변경이면 수집 중단 후 범위 재검토
- 검색 인덱스 용량 실패면 필드·분할 정책 재검토

## 14일 스파이크 Go 기준

- 매장별 14회 중 최소 13회 수집 성공
- 매장별 가격 파싱 성공률 95% 이상
- 종료일 unavailable 매장 0개
- 대표 검색어 30개 중 80% 이상이 아래 기준 충족
  - 2개 이상 매장에서 관련 상품 발견
  - 결과를 반환한 각 매장의 상위 `min(5, 결과 수)` 중 관련 상품 80% 이상
- 주요 카테고리 표본 관련성 검수

## 축소 기준

- unavailable 매장이 생기면 `6곳` 카피 제거
- 안정 유지 매장이 5곳 미만이면 매장 수를 줄여 재출발
- 대표 검색어 절반 이상이 한 매장 결과만 내면 별칭과 검색 규칙 재검토
- 특정 카테고리 오분류가 심하면 공개 카테고리 수를 줄이고 규칙부터 보정

## 보고서 보존

- 실행 결과: `data/runs/{timestamp}.json`
- 현재 manifest: `data/manifest.json`
- 검색 검수 후보: `data/search-evaluation.json`
- 가격 이력 기준선: `data/history/shop-prices/baseline.jsonl`
- 가격 변경·관측 이벤트: `data/history/shop-prices/events/{YYYY-MM}.jsonl`
- 사람이 작성한 기준 보고서: `docs/reports/{date}-{name}.md`

보고서는 당시 측정값을 보존하며 기존 보고서를 다시 쓰지 않고 새 보고서를 추가합니다.

## 사이트 배포 예정

- 정적 Next.js
- `output: "export"`
- Cloudflare Pages
- DB 없음
- 브라우저용 정적 JSON

공개 전 확인:

- 모바일·데스크톱 검색
- 한↔영 검색
- 카테고리 페이지
- 표시가격 정렬과 필터
- stale·unavailable 표시
- 원본 상품과 Shopify variant 링크
- 한 매장 실패 시 나머지 매장 유지
- 데이터 안내·개인정보·오류 신고

Vercel Hobby는 광고가 포함된 상업적 운영과 맞지 않아 현재 계획에서 제외합니다.
