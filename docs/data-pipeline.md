# 데이터 수집·검색 파이프라인

상태: 구현됨, 14일 안정성 검증 전  
기준 범위: 수집기, 데이터 계약, 정규화, 카테고리·검색 규칙, 자동 검증  
마스터 문서: [living-product-spec.md](living-product-spec.md)

## 개요

사용자 검색 시 매장 사이트를 실시간으로 호출하지 않습니다. 하루 한 번 공개 상품 데이터를 수집하고 검증한 뒤 정적 검색 파일을 생성합니다.

```text
매장 공개 페이지
→ 플랫폼별 수집기
→ 공통 상품 형식
→ 매장별 검증
→ 원본 데이터 저장
→ 검색·홈·카테고리 인덱스 생성
```

첫 수집 수치는 [reports/2026-08-17-first-run.md](reports/2026-08-17-first-run.md)에 보존합니다.

## 데이터 출처

| 매장 | 플랫폼 | 수집 방식 |
|---|---|---|
| 1004 Gourmet | Shopify | 공개 `/products.json`, variant 단위 |
| ASAK | Shopify | 공개 `/products.json`, variant 단위 |
| Shin Sun Mi | Odoo | `/shop?page=N` 순회 |
| Dubai One Mart | Cafe24 | 공개 카테고리 목록 순회 |
| DKJ | Cafe24 | 공개 카테고리 목록 순회 |
| Hanarum Mart | Cafe24 | 공개 카테고리 목록 순회 |

대형마트 Carrefour, Lulu, noon은 기술적 접근성과 한국 식품 중심 MVP 범위 때문에 제외합니다.

## 요청 원칙

- 공개 상품 페이지만 사용
- `robots.txt` 준수
- 매장별 요청 사이에 지연 적용
- 연락 가능한 식별자를 User-Agent에 포함
- 차단을 우회하지 않음
- 한 매장 실패 때문에 다른 매장 갱신을 막지 않음

## 플랫폼별 처리

### Shopify

- `/products.json`은 현재 접근 가능한 공개 storefront 응답이지만 전체 카탈로그용으로 보장된 공식 API로 간주하지 않음
- 응답 변경 감시 필요
- 모든 variant를 개별 레코드로 저장
- `Default Title`은 화면용 variant 이름에서 제거
- 상품 링크에 `?variant={variant_id}` 추가
- 재고는 variant의 `available` 사용
- SKU 또는 barcode에서 체크섬을 통과한 GTIN 후보 저장

### Odoo

- Shinsunmi는 현재 `page=0`과 `page=1`이 같은 첫 페이지를 반환하므로 `page=1`부터 시작
- 상품 ID가 더 이상 새로 나오지 않을 때 종료
- 상품 카드에서 이름, 가격, 재고, 상품 링크를 추출
- URL 앞부분의 숫자가 유효한 경우 GTIN 후보로 저장

### Cafe24

- 세 매장의 상품명·가격·통화·품절 마크업이 서로 다르므로 매장별 파서 훅 사용
- 추천·신상품·일반 목록에 반복되는 상품을 `product_no`로 제거
- 페이지가 공개한 실제 카테고리명을 저장
- OneMart 가격 영역, DKJ `data-price`, Hanarum Mart `DHS` 가격을 각각 처리
- `DHS`는 AED로 정규화
- Hanarum Mart는 세일 카테고리 하나가 아니라 실제 상품 카테고리 46개를 순회
- 추천 집계 카테고리 79·83은 제외하고 `product_no`로 중복 제거

## 원본 상품 데이터 계약

```json
{
  "source_product_id": "1876",
  "source_variant_id": null,
  "variant_name": null,
  "name_raw": "Weekend Sale] 상품명_유통기한 2027. 07. 31 [8800000000000]",
  "name_clean": "상품명",
  "price": 49.35,
  "compare_at_price": null,
  "availability": "in_stock",
  "source_categories": ["간편식/통조림"],
  "category_ids": ["ready-meals"],
  "expiry_date": "2027-07-31",
  "promotion_label": "Weekend Sale",
  "gtin_candidate": "8800000000000",
  "price_status": "valid",
  "url": "https://store.example/product/...",
  "source_image_url": "https://store.example/image/product.jpg"
}
```

유일성은 `shop + source_product_id + source_variant_id`입니다. variant가 없을 때 공개 인덱스의 `rid`는 `_`를 사용합니다.

```text
onemart:1876:_
asaks:12345:67890
```

`fetched_at`은 상품마다 반복하지 않고 매장 파일 메타에 한 번만 저장합니다. 통화는 AED로
정규화합니다. `source_image_url`은 없으면 `null`이며 원본 데이터에만 저장하고 공개 인덱스와
가격 이력에는 넣지 않습니다. 상세 기준은 [product-images.md](product-images.md)를 따릅니다.

## 상품명과 메타데이터 정규화

상품명에 포함된 정보를 버리지 않습니다.

- 유통기한
- Weekend Sale
- Special Sale
- Free
- Gift
- 1+1
- GTIN 후보

이들은 별도 필드로 옮기고 원래 상품명도 보존합니다. 정제 결과가 비어버리면 원래 상품명을 사용합니다.

가격 0은 자동으로 무료 상품으로 인정하지 않습니다. 원문에 `Free`, `Gift` 같은 명시적 근거가 있을 때만 무료 프로모션으로 분류합니다.

## 재고

```text
in_stock
out_of_stock
unknown
```

재고 미확인은 판매 중이라고 단정하지 않습니다.

**검색 일치 단계에서는 품절 상품도 보존합니다.** 기본값인 `품절 제외` 필터가 숨기며, 사용자가 필터를 끄면 재고 상품 뒤에 표시합니다. `unknown`은 품절로 취급하지 않습니다.

## 카테고리 분류

카테고리 정의는 베타 스위치에 따라 두 곳에서 옵니다.

```
베타 ON  (공식 사이트)   config/category_rules.json   새 15종 + 논할랄
베타 OFF (복구 경로)     config/categories.json       기존 12종
```

`scraper.main --beta-categories` 가 이 스위치입니다. **두 파일 모두 살아 있어야
합니다.** 베타를 끄는 것이 공식 복구 경로이므로 옛 정의를 지우면 되돌아갈 곳이
없어집니다.

분류 우선순위:

1. 매장별로 정확히 매핑된 원본 카테고리
2. 매장의 일반 원본 카테고리 단어
3. 상품명 키워드
4. 일치하지 않으면 `other`

상품은 여러 카테고리에 들어갈 수 있습니다. `생활용품`처럼 원본 카테고리가 명확한 경우 상품명에 식품 단어가 있어도 식품으로 다시 분류하지 않습니다.

원본 상품명과 원본 카테고리를 저장하므로 규칙 변경 후 재수집하지 않고 다시 분류할 수 있습니다.

```bash
python -m scraper.main --reclassify --output data --public-output public/data
```

## 검색 정규화

```text
NFKC 유니코드 정규화
→ 소문자화
→ 특수문자를 공백으로 치환
→ 연속 공백 축소
→ 토큰화
→ 별칭 확장
```

특수문자를 삭제하면 `120g-5pack`이 `120g5pack`으로 붙으므로 공백으로 치환합니다.

별칭은 `config/aliases.json`의 동의어 그룹을 양방향으로 사용합니다.

`weak` 필드는 파일과 타입에 남아 있지만 **현재 채점은 읽지 않습니다.** `noodle`처럼 범위가 넓은 단어도 `syn`에 있으면 같은 가중치로 걸립니다. 가중치를 나누던 구현은 브라우저로 옮기면서 따라오지 않았습니다.

검색어는 길이와 무관하게 부분 문자열로 맞춥니다. `신라면`·`진간장`처럼 합성된 상품명 내부에서도 찾지만, 같은 이유로 한 글자 `김`에 `김치`·`김밥`이 함께 나옵니다. 이것을 좁힐지는 아직 정하지 않았습니다.

검색 순위:

1. 원문 정확 일치
2. 모든 검색 토큰 일치
3. 별칭 일치
4. 별칭이 지정한 의도 카테고리 보정 (이미 이름으로 걸린 상품에만, 한 번만)
5. 품절 상품은 표시 단계에서 재고 상품 뒤로 (검색 일치 여부는 바꾸지 않습니다)

브랜드·카테고리의 일반적인 인기 순위는 만들지 않습니다. 현재 카테고리 보정은 `간장` 검색에서 생활용품 간장 종지보다 실제 소스를 먼저 보여주는 등 명시적 검색 의도 보정에만 사용합니다.

## 자동 검증

매장별 검증:

- 상품 수 0 금지
- 매장별 최소 상품 수 미달 금지. Hanarum Mart는 첫 실행부터 100개 미만이면 실패
- 직전 정상 수집 대비 30% 이상 급감 시 실패
- 가격 파싱 성공률 95% 이상
- `shop + product_id + variant_id` 중복 금지
- 매장별 최소 기대 페이지 확인
- 유효한 양수 가격 또는 근거 있는 무료 프로모션
- 허용된 재고 상태
- 유효한 원본 URL
- 이미지 주소가 있으면 유효한 HTTP(S) URL

공통 검증:

- gzip 검색 인덱스 용량 예산
- 저장 HTML 형태를 재현한 플랫폼 파서 테스트
- 검색 채점 계약: 띄어쓰기·양방향 별칭·품절 제외·카테고리 가산점·현지화 이름·정렬 고정
  (`e2e/search-scoring.spec.ts`가 실제 `scoreProducts()`를 부릅니다)
- 생활용품과 식품 카테고리 충돌 방지

운영 검증에는 bare `assert`를 사용하지 않고 명시적으로 실패시킵니다. fixture 테스트에는 `assert`를 사용합니다.

## 가격 성공률

매장별 계산식:

```text
(양수 가격 파싱 성공 + 근거가 있는 무료 프로모션) ÷ 발견한 전체 상품
```

전체 통합 성공률을 사용하면 상품 수가 큰 매장이 작은 매장의 실패를 가릴 수 있으므로 금지합니다.

## 신선도와 실패 격리

- `fresh`: 마지막 성공 후 36시간 이내
- `stale`: 36시간 초과, 이전 정상 데이터 유지
- `unavailable`: 7일 이상 성공 없음, 공개 결과에서 제외

한 매장만 실패하면 나머지 매장은 갱신합니다. 실패한 매장은 마지막 정상 파일을 유지하고 manifest의 시도 시각과 오류를 갱신합니다.

## 생성 파일

```text
data/
  manifest.json
  shops/{shop}.json
  runs/{timestamp}.json
  history/shop-prices/baseline.jsonl
  history/shop-prices/events/{YYYY-MM}.jsonl

public/data/
  search-index.json
  home.json
  categories/{category}.json
```

`search-index.json`에는 카드 표시 필드, 매장 표시명·신선도, 양방향 별칭이 들어갑니다. `home.json`은 특정 매장이 독점하지 않도록 매장별 상품을 번갈아 선택합니다.

## 가격 이력 구현

한인마트 물가지수를 위해 최신 상품 파일과 별도로 가격 상태 이력을 보존합니다. 전 상품을 매일 반복 저장하지 않고 다음 이벤트 계약을 사용합니다.

- `baseline`: 최초 `rid`별 전체 상태
- `add`: 새 상품의 전체 상태
- `update`: 변경된 필드만 저장한 patch
- `remove`: 정상 수집에서 사라진 `rid`
- `shop_observation`: 매장별 `success|failure`; 변경 없음과 수집 실패를 구분

상태 필드는 `category_ids`, `price`, `compare_at_price`, `availability`, `promotion_label`, `expiry_date`입니다. 이벤트 ID로 같은 날짜의 동일 이벤트를 중복 기록하지 않습니다. `category_ids`는 순서 없는 집합으로 정규화해 배열 순서만 바뀐 경우를 변화로 세지 않습니다.

가격 이력은 브라우저용 공개 인덱스에 포함하지 않고 오프라인 지수 빌드에만 사용합니다. 상세 산식과 제외 규칙은 [living-cost.md](living-cost.md)를 따릅니다.

### 결정적 출력

매장 상품 파일은 `rid` 기준으로 저장하고 검색·카테고리 결과는 마지막 동률 조건에 `rid`를 사용합니다. Cafe24에서 같은 상품이 특가와 정규 카테고리에 중복 노출되면 모든 `source_categories`를 합친 뒤 한 번만 최종 분류합니다. 따라서 임시 fallback인 `other`가 실제 카테고리와 함께 남지 않습니다.

## 현재 검증 상태

- Python 자동 테스트 45개 통과
- Hanarum Mart 보정 후 전체 4,875개
- 검색 인덱스 gzip 205,752바이트, 약 201KiB
- 대표 검색어 30개 모두 2개 이상 매장에서 결과 반환
- 각 매장 상위 5개의 수동 관련성 검수는 계속 필요

최초 숫자는 [reports/2026-08-17-first-run.md](reports/2026-08-17-first-run.md), 현재 보정 숫자는 [reports/2026-08-17-hmart-coverage-fix.md](reports/2026-08-17-hmart-coverage-fix.md)를 기준으로 합니다.
