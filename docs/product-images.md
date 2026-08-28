# 상품 이미지 운영 기준

## 현재 단계

상품 이미지는 매장 단위로 공개합니다. **2026-08-22 현재 6개 매장 4,921개 상품 중
4,920개가 `korea-in-uae.com` 에 실제로 보입니다.** 남은 1개는 1004 Gourmet가
원본 이미지 주소를 제공하지 않는 상품입니다.

```
주소 수집       완료   4,921개 중 4,920개
시험 변환       완료   매장별 100장, 실패 0건
초기 미러링      완료   당시 4,840장 / 87.2MB / 560px WebP / 실패 0건 / 40.3분
빠진 사진 수집   완료   필요한 상품만 추가 수집. 기존 사진은 다시 받지 않음
공개            6개 매장 4,920개 / image manifest active
```

원본 주소는 원본 상품 데이터(`data/shops/*.json`)에만 저장합니다.
공개 검색 인덱스에는 R2 미러 주소만 나갑니다.

최초 실측 결과는 [2026-08-19 상품 이미지 URL 확보율](reports/2026-08-19-product-image-url-coverage.md)에
보존합니다. 4,862개 중 4,861개(99.98%)에서 주소가 확인됐습니다.

매장별 100장 시험 변환도 완료했습니다. 결과는
[2026-08-19 상품 이미지 시험 변환 실측](reports/2026-08-19-image-trial-conversion.md)에 보존합니다.
600장 전부 다운로드 성공했고, 카드 크기 WebP 로 변환하면 전체 약 69 MB, 동시 4개 수집 시 약 18분입니다.
다만 `hmart`(226px)와 `onemart`(322px)는 원본이 카드 크기 480px 보다 작아 카드 표시 크기를
다시 정해야 합니다.

매장별로 다음 값을 관찰합니다.

- 수집 상품 수
- 대표 이미지 주소가 있는 상품 수와 확보율
- 이미지 주소의 7일간 안정성
- placeholder, 배너, 중복 이미지와 다운로드 실패 비율
- 매장별 100장 시험 변환의 실제 크기와 화질

이미지 확보율은 배포 실패 조건으로 사용하지 않습니다. 사진이 없는 상품도 정상 상품이며,
향후 화면에서는 중립 placeholder를 사용합니다.

## 데이터 계약

- `source_image_url`: 매장 페이지에서 얻은 대표 이미지 원본 주소. 원본 매장 데이터에만 저장
- 공개 검색 인덱스에는 `source_image_url`을 넣지 않음
- 가격 이력의 `add|update|remove` 이벤트에는 이미지 변경을 넣지 않음
- 이미지 공개 상태와 갱신은 `data/image-manifest.json`에서 가격 이력과 분리해 추적
- Shopify는 variant 대표 이미지, `image_id` 대응 이미지, 상품 대표 이미지 순으로 선택
- Cafe24와 Odoo는 상품 카드 내부의 실제 상품 이미지 속성만 사용하고 placeholder는 제외

## 공개 전 필수 조건

**2026-08-19 조정.** 공개 전략을 "먼저 라이브에 올리고 혼자 보며 다듬는다"로 바꾸면서
조건을 나눴습니다. 근거는 [roadmap.md 의 공개 전략](roadmap.md)을 봅니다.

### 반드시 먼저 갖출 것

1. **이미지 삭제·수정 요청을 받을 연락처** ✅ 2026-08-19 완료
   연락처는 `ruddhks1214@gmail.com` 입니다. `data-guide` 페이지의 `#report` 영역에
   표시하며 푸터에서 `문의`로 링크합니다. 2026-08-25 라이브 사이트에서 재확인했습니다.

   전용 주소(`contact@korea-in-uae.com`)로 옮기는 건은 아직 결정 전입니다.
   선택지와 제약은 [roadmap.md 의 미결 항목](roadmap.md)에 있습니다.

   화면 문구는 "문의사항은 이메일로 보내주세요"로만 둡니다. 사진을 따로 언급하지 않습니다.
   먼저 사진 이야기를 꺼내는 것보다 문의 창구를 열어두는 편이 자연스럽고, 요청이 오면
   응한다는 실제 약속은 그대로입니다.

   처리 절차: 요청이 오면 해당 매장 또는 상품의 사진을 내리고 재수집 대상에서 제외합니다.
   방문자가 적어도 공개는 공개이고 사진은 매장 또는 제조사의 저작물이므로 연락 경로가 필요합니다.
2. **이미지 단위로 내릴 수 있는 구조**

   **2026-08-20 정정.** 이전 판은 "저장 경로에 `shop` 과 `rid` 를 넣으면 충족되고
   별도 manifest 없이도 된다"고 적었습니다. **부족합니다.**

   같은 사진을 여러 `rid` 가 공유합니다(asaks 는 590행이 575장을 씁니다).
   `rid` 하나만 내려도 **같은 이미지가 다른 `rid` 를 통해 계속 공개됩니다.**
   저작권 삭제 요청에는 이걸로 대응이 안 됩니다.

   그래서 상품 연결 해제와 이미지 자체 차단을 나눕니다.

   ```
   상품 소멸        해당 rid 만 stale + missing_since. 다른 참조가 남으면 객체 유지
   이미지 삭제 요청   blocked_objects["shop:hash"] → 그 매장의 모든 rid 에서 제거
                   → R2 객체 삭제 → 캐시 purge (30일 유예를 기다리지 않음)
   ```

   따라서 **manifest 는 필수입니다.** 아래 3번에서 옮겨 왔습니다.

### 나중에 갖춰도 되는 것
4. 이미지 실패가 가격 수집과 카탈로그 배포를 막지 않는 독립 파이프라인
   — 가격 배포와 이미지 상태 점검의 실패 경로를 분리했고, 신규·변경 사진 동기화도
   비차단 단계로 일일 workflow에 연결했습니다. 사진 한 장이 실패해도 가격 배포는 계속됩니다
5. 새 이미지 경로가 라이브 사이트에 전달되는 배포 경로
   — 2026-08-21 자동 배포로 충족됩니다. 일일 workflow 가 `korea-in-uae.com` 에
   최신 `main` 을 배포하고, 배포 후 스모크가 실패하면 rollback 합니다

### 다운로더

**2026-08-20 정정.** 이전 판은 허용 도메인·내부 주소 차단·크기·형식·해상도 제한이
`HttpClient` 재사용으로 "상당 부분 충족"된다고 적었습니다. **사실이 아니었습니다.**
`scraper/http.py` 에 있는 것은 아래 다섯 가지뿐이고, 나열했던 세 가지는 하나도 없었습니다.

```
있음   robots.txt 확인 · 호스트별 딜레이 · 재시도 · 식별 User-Agent · 타임아웃
없음   허용 도메인 · HTTPS 강제 · 사설/루프백 IP 차단 · 리다이렉트 목적지 재검사
       응답 용량 상한 · Content-Type 검사 · 픽셀 상한
```

특히 다음 세 가지가 실제 위험입니다.

- **응답 용량 상한 없음** — `.content` 가 응답 전체를 메모리에 올립니다
- **리다이렉트 목적지 재검사 없음** — robots 는 최초 URL 만 보는데 requests 는 자동으로 따라갑니다
- **픽셀 상한 없음** — Pillow 기본값은 약 1억 7,895만 픽셀까지 **경고만** 하고 통과시킵니다.
  차단은 그 두 배가 넘을 때부터입니다

이미지 전용 검증은 `scraper/image_fetch.py` 가 따로 소유합니다.
`HttpClient` 는 매일 자동으로 도는 상품 수집(`scraper.main`, 어댑터 3종)이 쓰므로
이미지 요구사항 때문에 고치지 않습니다. 세션 설정 정도만 공유합니다.

## 저장과 화면 원칙 — 2026-08-20 확정

- **일반 Git 저장소가 아니라 R2 에 저장합니다.** 87MB 를 Git 이력에 영구히 남기지 않습니다
- 저장 키는 **`images/{shop}/{content_hash}.webp`** 입니다.
  `content_hash` 는 **서비스할 변환 완료 WebP 바이트**로 계산합니다
  - `rid` 를 경로에 넣지 않습니다. 넣으면 같은 사진이 variant 수만큼 중복 저장됩니다.
    상품과 이미지의 연결은 경로가 아니라 manifest 가 담당합니다
  - 내용이 바뀌면 주소가 바뀌므로 캐시 무효화가 따로 필요 없습니다
  - 원격에서 온 값이 파일명에 닿지 않으므로 경로 순회 위험이 사라집니다
- 원본 주소는 세 곳이 각기 다른 것을 가집니다. 중복 저장하지 않습니다

  ```
  data/shops/*.json           원본 전체 URL       실제 요청에 그대로 사용
  data/image-manifest.json    정규화 source_key   변경 감지 비교용 (비공개)
  공개 검색 인덱스              R2 미러 URL 만      원본 주소를 넣지 않음
  ```
- 상품 소멸 시 화면에서는 숨기고 사본은 30일 유예 후 정리합니다.
  이미지 교체로 참조를 잃은 객체도 30일 보관합니다
- 카드에서는 고정 비율, `object-fit: contain`, lazy loading, 상품명 alt 와 실패 fallback 을 씁니다
- 사진 유무를 검색 순위에 사용하지 않습니다
- 초기 공개는 매장 단위로 나눠 진행합니다.
  `publication_status` 가 `pending` → `active` 로 바뀐 매장만 화면에 나옵니다

### 갱신 SLA

이미지 주소의 쿼리스트링만 바뀌는 경우가 있습니다(shinsunmi 는 매일 `?unique=` 가 바뀝니다).
이를 이미지 변경으로 취급하면 매일 218장을 헛되이 다시 받게 되므로 취급하지 않습니다.

대신 주 1회 조건부 요청으로 실제 내용 변경을 확인합니다.
따라서 **쿼리만 바뀐 실제 이미지 변경은 최대 7일 늦게 반영됩니다.** 의도된 계약입니다.

## 별도 작업

구매 목록의 localStorage를 `rid` 전용 구조로 바꾸는 일은 이미지 도입과 분리합니다. 기존 저장
스키마 마이그레이션과 현재 인덱스 결합이 필요한 독립 변경이기 때문입니다.

---

# 인수인계 — 2026-08-21

> **대화 기록 없이 저장소만 읽고 이어받는 사람을 위한 절이다.**
> 이 절과 `docs/roadmap.md` 만 읽으면 다음 작업을 시작할 수 있어야 한다.

## 지금 어디에 있나

**기반 설계와 6개 매장 공개는 완료됐다.** 이 절의 canary 설명은 구현 경위를 보존한
과거 기록이며, 신규·변경분 자동 감지는 2026-08-28 구현했습니다. 다음 작업은
주간 조건부 전수 점검과 30일 GC입니다.

```
Phase 0   Git 이력 정리 · 문서 정정                        ✅ main 병합 (PR #8)
Phase 1   R2 버킷 · 도메인 · 캐시 · 카드 렌더 검증           ✅ main 병합 (PR #8)
2a~2c     image_fetch.py (안전 다운로더) + robots.py 추출    ✅ main 병합 (PR #8)
2d        image_manifest.py (상태·차단·CAS)                ✅ PR #9 병합
2e~2g     실행기 연결 · bootstrap · 인덱서 · canary 공개     ✅ 공식 도메인 확인
2h        manifest 기준 신규·변경 자동 동기화                 🔄 PR·운영 실행 검증 대기
```

**PR #9 는 병합됐다.** 병합 커밋 `7cf236b`. (현재 `main` 의 SHA 는 적지 않는다 —
일일 데이터 봇이 매일 커밋해 금방 낡는다.)

```
25d841b  배포물에서 중복 로컬 이미지 제거 (96MB)
7a7feb6  Hanarum Mart 실행기·bootstrap·인덱스·테스트
9d1bd32  manifest 갱신 손실·오래된 쓰기 방지 (CAS + flock)
7f6ef9c  객체 단위 차단 (takedown)
db117c7  pending 을 GC 보호 대상에 포함
5ad3b73  세 진입점 상태 계약 + 재현 가능한 뮤테이션 검사
c4f039c  manifest 상태 전이
```

## Hanarum Mart canary 당시의 완료 기준

**코드도 테스트도 아니다.** 이것 하나다.

> `korea-in-uae.com` 에서 Hanarum Mart 상품 이미지가 실제로 보인다.

hmart 를 고른 근거(2026-08-21 실측):

```
매장         상품    주소있음   로컬있음   누락   고유객체
hmart        218      218      218      0     215   ← 가장 작고 누락 0
onemart      474      474      473      1     473
asaks        590      590      590      0     571
shinsunmi    941      941      930     11     925
dkj         1201     1201     1198      3    1190
1004        1442     1441     1441      0    1420
```

## 이번에 구현한 범위

```
1  image_fetch + image_manifest 를 image_mirror 실행기에 연결
2  기존 로컬 hmart 이미지를 재사용해 bootstrap (네트워크 0회)
3  content_hash 와 object_key 생성
4  업로드 **전에** is_blocked 검사
5  차단되지 않은 객체만 R2 업로드
6  원격 HEAD 로 존재 확인
7  pending → active
8  ConcurrentUpdate 시 최신 manifest 재로드 후 5단계 계약으로 재평가
9  disabled 를 객체 삭제 신호로 쓰지 않는다
10 manifest 저장 후 공개 검색 인덱스에 R2 URL(`im`) 추가
11 홈페이지 카드와 fallback 확인
12 테스트·뮤테이션·typecheck·build·Playwright
13 기능 브랜치 push → korea-in-uae.com 배포
14 공식 도메인에서 hmart 이미지 확인 ✅
```

**필수 실행기 테스트 6개**

```
blocked 키면 uploader.put·head 가 0회
업로드 후 차단 경쟁 → active 로 안 만들고 객체 멱등 삭제
rid 만 disabled → 공유 객체를 삭제하지 않음
업로드 후 저장 전 중단 → 재실행 가능
이미 active 인 동일 작업 → 완료로 처리
다른 object_key 로 바뀜 → 오래된 결과 폐기
```

## canary 당시 뒤로 미룬 것

**이번에 하지 않는다.** 규모상 공개를 막지 않는다.

```
prune_expired_pending()      30일 넘게 없던 pending 행 제거
30일 GC                      retired_objects 소비 + LastModified 대조
orphan 자동 삭제              R2 목록 ↔ manifest 참조 대조
주간 전수 점검 자동화           조건부 요청 sweep
이미지 파이프라인 자동화        ✅ manifest 기준 일일 비차단 단계 구현
```

R2 에 고아 객체가 잠시 남는 것은 현재 규모에서 공개를 막는 문제가 아니다.
설계 근거는 `.claude/plans/` 가 아니라 이 문서와 `roadmap.md` 에 남아 있다.

## 실제 완료된 것

```
Hanarum Mart canary   korea-in-uae.com 에서 hmart 218개 사진이 실제로 보인다
                      무작위 12장 해시 대조 · 브라우저 확인
6개 매장 확대          4,921개 중 4,920개 공개. 매장마다 R2 표본·브라우저 검증
manifest              공개 상품 4,920개 active
배포물 중복 제거        Vinext 가 public/ 를 dist/client/ 로 복사해 96MB 가 중복됐다
                      scripts/prune-build-assets.mjs 가 빌드 후 지운다
이미지 장애 분리        R2 가 죽어도 가격 push·배포·롤백이 막히지 않는다 (아래)
```

## 현재 실행 경로

```
scraper/image_fetch.py       안전 다운로더 (호스트 허용·사설 IP·홉별 재검사·상한)
scraper/image_manifest.py    상태·차단·CAS+flock
scraper/image_runner.py      업로드 전 차단 검사 → put → HEAD → active → CAS 저장
scraper/image_bootstrap.py   로컬 이미지 → manifest 초안 (네트워크 0회)
scripts/publish_images.py    매장 하나를 R2 에 올리는 수동 도구
scraper/image_sync.py        이번 수집 성공 매장의 신규·주소변경 사진만 안전하게 동기화
scripts/sync_images.py       일일 자동 동기화 진입점 (`--dry-run` 지원)
scraper/indexer.py           image-manifest 의 active 만 im 으로 내보낸다
```

> **`scraper/image_mirror.py` 는 레거시다.** 상품 ID 파일명과 공용 `HttpClient` 를
> 쓰는 옛 구현이며 **실행 금지**다. 개편 대상도 아니다 — `image_runner.py` 가
> 그 자리를 대신한다. 지우지 않은 것은 `image_trial.py` 와 함께 측정 이력을
> 남겨두기 위해서다.

## 미완료 · 발견된 문제

```
R2 고아 객체 11개      Phase 1 시험 업로드분이 manifest 에 연결되지 않은 채 남아 있다
                      images/1004/da571b80… · images/asaks/fbbc5678… 등
                      공개를 막지 않고 비용도 무시할 수준. 30일 GC 구현 시 정리한다

prune_expired_pending  30일 넘게 없던 pending 행 제거. 미구현
30일 GC               retired_objects 소비 + R2 목록 대조. 미구현
orphan 자동 삭제       위와 함께. 미구현
주간 전수 점검          조건부 요청 sweep 자동화. 미구현
이미지 파이프라인 자동화  구현 완료. PR·첫 운영 실행 검증 대기
```

## 6개 매장 공개 완료 (2026-08-22)

**매장 확대는 끝났다. 다시 하지 않는다.**

```
1004       1,443 / 1,444     남은 1개는 매장이 원본 주소를 주지 않는다
dkj        1,200 / 1,200
shinsunmi    989 /   989
asaks        590 /   590
onemart      480 /   480
hmart        218 /   218
           ─────
합계       4,920 / 4,921
```

기존 로컬 사진은 다시 받지 않았다. 매장 서버에 나간 요청은 빠져 있던 것만
합쳐 101건이다(shinsunmi 76 · onemart 12 · dkj 10 · 1004 3).

## 다음에 가장 먼저 할 일

```
1  자동 동기화 운영 검증     첫 일일 실행에서 신규·주소변경 대상·R2 HEAD·공개 인덱스를 확인
2  주간 조건부 전수 점검     주소가 그대로인 원본 내용 변경도 ETag/Last-Modified로 확인
3  GC                   prune_expired_pending → retired_objects 소비 →
                        초기 시험 업로드로 남은 고아 객체 11개 정리
```

자동 경로는 `data/image-manifest.json`을 기준으로 고릅니다. 로컬 이미지 폴더는
gitignore라 CI에 없으므로 선택 근거로 쓰지 않습니다. 2026-08-28 dry-run에서
신규 87개·정규화 후 실제 주소 변경 13개를 골랐고, 날짜성 쿼리만 바뀐 수천 건은 제외했습니다.

장애 때만 쓰는 **수동 복구 절차**:

```bash
.venv/bin/python scripts/fetch_missing_images.py --shop {shop}   # 빠진 것만
.venv/bin/python -m scraper.image_bootstrap --shops {shop}
.venv/bin/python scripts/publish_images.py --shop {shop}
.venv/bin/python -m scraper.main --reclassify --output data --public-output public/data
```

## 관련 브랜치·PR·커밋

```
PR #8   Phase 0·1 + 안전 다운로더        병합
PR #9   manifest + canary               병합 (병합 커밋 7cf236b)
PR #10  이미지 장애를 차단 경로에서 분리   병합 (병합 커밋 ea6c582)
PR #14  일일 배포를 공식 도메인으로       병합 (병합 커밋 7847e93)
PR #21  ASAK 590                       병합
PR #23  빠진 사진만 받는 수집기          병합
PR #24  Shin Sun Mi 990                병합
PR #25  카탈로그를 Worker 번들에서 분리   병합
PR #27  DKJ 1,200                      병합
PR #28  1004 1,443                     병합
PR #29  Dubai One Mart 480             병합
```

**2026-08-22 사이트 전체 다운 사고를 기억할 것.** 전체 인덱스를 서버 번들에
정적 import 하고 있었는데, 이미지 URL 이 늘며 무료 Worker 의 요청당 CPU 를
넘겨 홈과 `/privacy` 까지 503 이 났다. 롤백으로도 복구되지 않았다.
지금은 검색·카테고리 데이터를 브라우저가 `/data/**` 에서 받는다.
**`public/data/*.json` 을 `app/` 에서 정적 import 하지 말 것.** `home.json`
(5.8 KB)만 예외다.

**2026-08-21 공식 도메인 전환 완료.** `korea-in-uae.com` 이 Worker 커스텀 도메인이
됐고 일일 workflow 가 매일 배포한다. `test.korea-in-uae.com` 도 같은 Worker 를 가리키며
`--domain` 에 함께 넘긴다 — 대피처가 아니라 DNS 문제와 코드 문제를 가르는 진단 경로다.
이미지 점검(`image-health`)도 공식 도메인을 대상으로 돈다.

## 명령어와 검증

```bash
# 테스트
.venv/bin/python -m pytest -q

# 가드가 실제로 테스트에 걸리는지 (약 21초)
.venv/bin/python scripts/mutation_check.py

# 프런트엔드
npm run typecheck && npm run build
npm run test:e2e             # 차단형. R2 없이도 통과해야 한다
npm run test:image-health    # 실제 R2 로드. 비차단
# 3000번 포트에 낡은 서버가 없는지 먼저 확인한다

# 배포된 사이트를 대상으로 이미지 점검 (workflow 가 도는 것과 같은 주소)
E2E_BASE_URL=https://korea-in-uae.com npm run test:image-health

# R2 (계정 511b0ccd26ea2edb79d1dd62beefbdde, 버킷 korea-in-uae-images)
npx wrangler r2 object put korea-in-uae-images/images/{shop}/{hash}.webp \
  --file=... --content-type=image/webp \
  --cache-control="public,max-age=31536000,immutable" --remote

# --remote 없이 올리면 로컬 Miniflare 에만 들어가고 실패하지 않는다

# 배포 후 공식 도메인 확인
curl -sI https://images.korea-in-uae.com/images/hmart/{hash}.webp
E2E_BASE_URL=https://korea-in-uae.com npx playwright test smoke
```

`r2.dev` 는 시험 후 비활성화했다(401). 공개 경로는 `images.korea-in-uae.com` 뿐이다.
