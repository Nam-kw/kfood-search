# 생활물가 출처·과거 데이터 검증 보고서

검증일: 2026-08-18  
범위: WAM 연료 가격, MOET Essential Goods Prices Platform

## 결론

- 연료 가격: 최근 12개월 데이터 구성 가능
- MOET 생필품: 기술적 현재값 수집 가능, 공식 공개 1년 이력은 불가능
- 한인마트 물가지수: 현재 일일 수집을 가격 이력으로 별도 보존해야 함

## WAM 연료 가격

### 자동수집

- `robots.txt`는 기사와 사이트맵을 허용하고 검색 경로만 차단
- 주 뉴스 사이트맵이 언어·연도·월별 뉴스 사이트맵을 제공
- 월별 사이트맵의 제목으로 Fuel Price Committee 발표 발견 가능
- 기사 JSON-LD에 `headline`, `articleBody`, `datePublished` 존재
- 기사 본문에서 적용 월과 Super 98, Special 95, E-Plus 91, Diesel 네 가격 추출 가능

2026년 8월 공식 발표를 표본으로 네 가격을 모두 추출했고 ADNOC 현재 공개값과 일치했습니다.

### 최근 12개월

2025년 9월부터 2026년 8월까지 12개 적용 월을 조사했습니다.

- 영문 WAM 월별 사이트맵에서 11개 발표 자동 발견
- 2026년 4월 발표는 영문 WAM 월별 사이트맵에서 발견되지 않음
- 2026년 4월 값은 UAE Fuel Price Committee 발표를 인용한 복수 UAE 언론에서 동일하게 확인

따라서 12개월 그래프는 만들 수 있지만, 각 월 레코드에 출처 등급을 두고 WAM 원문이 없는 달은 보조 출처와 수동 검증 상태를 표시해야 합니다.

## MOET 생필품

### 자동수집

식별된 `KoreaInUAEbot/0.1 (https://korea-in-uae.com/)` 요청으로 확인했습니다.

- HTTP 200
- 응답 HTML 약 976KB
- 인증·로그인 불필요
- robots.txt는 대상 경로 허용
- 서버 HTML에 표 전체 포함
- 18개 품목 행
- 13개 유통업체 열
- 234개 품목·매장 조합 중 현재 가격 145개, 미제공 89개
- 공식 갱신 시각: 2026-08-11 00:00

응답은 `ETag`와 `Last-Modified` 없이 `no-store`이므로 하루 한 번 전체 HTML을 받고 공식 갱신 시각 또는 내용 해시가 바뀔 때만 저장하는 방식이 적합합니다.

페이지 내부 필터 응답은 정확한 `standardizedPrice`를 제공하지만 전체 약 205,924행입니다. 현재 목표에는 과도하므로 전체 API 수집은 하지 않습니다.

### 과거 데이터

- 대외 공개 플랫폼 출시일: 2026-04-19
- 현재 페이지와 공개 필터 응답에서 과거 시점 필드 또는 공식 이력 조회 기능을 찾지 못함
- 검색엔진의 과거 캐시 조각은 완전성과 지속성을 보장하지 않아 공식 이력으로 사용하지 않음

따라서 2025년 8월부터의 공식 공개 1년치를 구성할 수 없습니다. 가능한 선택지는 2026년 4월 이후 MOET에 과거 데이터 제공을 요청하거나, Korea in UAE가 지금부터 자체 스냅샷을 축적하는 것입니다.

## 권장 검증

- MOET를 7일간 하루 1회 수집
- 18개 행·13개 매장 열 구조 유지 확인
- 가격 누락은 허용하되 파싱 구조 실패와 구분
- 공식 갱신 시각과 내용 해시 저장
- WAM 과거 기사 fixture로 적용 월과 네 가격 파서 테스트
- 수집 실패 시 마지막 정상값 유지

## 검증 출처

- [WAM robots.txt](https://www.wam.ae/robots.txt)
- [WAM sitemap index](https://www.wam.ae/sitemap.xml)
- [WAM 2026년 8월 연료 가격 발표](https://www.wam.ae/en/article/17clghp-uae-fuel-price-committee-announces-prices-for)
- [MOET Essential Goods Prices Platform](https://www.moet.gov.ae/en/essential-goods-prices-platform?hl=en-US)
- [MOET 플랫폼 출시 발표](https://www.moet.gov.ae/en/-/ministry-of-economy-and-tourism-launches-essential-goods-prices-platform-to-promote-smart-shopping-and-reinforce-price-transparency-and-stability)
- [MOET Open Data Policy](https://www.moet.gov.ae/en/web/guest/open-data-policy)
- [2026년 4월 연료 가격 보조 출처](https://en.aletihad.ae/news/business/4655142/uae-fuel-price-committee-announces-prices-for-april)
