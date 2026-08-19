# Korea in UAE

`Korea in UAE`는 UAE의 한국 식품점 6곳에서 공개된 상품명, 가격, 재고, 카테고리를 한곳에서 탐색하게 하는 서비스입니다. 공식 도메인은 `korea-in-uae.com`입니다.

이 저장소에는 하루 한 번 상품 데이터를 수집·검증하는 Python 수집기와 공개 웹사이트가 함께 있습니다.

현재 서비스는 공개된 v1을 운영하면서 **14일 수집 안정성 검증, 배포 안전장치, 상품 이미지 도입 준비**를 병행하고 있습니다.

## 문서

- [마스터 명세](docs/living-product-spec.md)
- [프로젝트 로드맵](docs/roadmap.md)
- [제품 명세](docs/product-spec.md)
- [홈페이지 와이어프레임](docs/homepage-wireframe.md)
- [데이터 파이프라인](docs/data-pipeline.md)
- [구매 목록과 매장 연결](docs/purchase-handoff.md)
- [생활물가와 한인마트 물가지수](docs/living-cost.md)
- [운영·자동화 가이드](docs/operations.md)
- [개발·배포 프로세스](docs/development-process.md)
- [상품 이미지 운영 기준](docs/product-images.md)
- [결정 기록](docs/decision-log.md)
- [첫 전체 수집 보고서](docs/reports/2026-08-17-first-run.md)
- [Hanarum Mart 카테고리 보정 보고서](docs/reports/2026-08-17-hmart-coverage-fix.md)
- [생활물가 출처 검증 보고서](docs/reports/2026-08-18-living-cost-source-feasibility.md)

## 빠른 시작

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
.venv/bin/python -m scraper.main --output data --public-output public/data
.venv/bin/python -m scraper.main --check --output data
.venv/bin/pytest
```

일부 매장 실행, 재분류, 검색 평가, GitHub Actions 설정은 [운영·자동화 가이드](docs/operations.md)를 봅니다.

## 주요 출력

- `data/shops/{shop}.json`: 검증을 통과한 매장별 원본 데이터
- `data/manifest.json`: 매장별 마지막 시도·성공 시각과 상태
- `data/runs/{timestamp}.json`: 실행 기록
- `data/history/shop-prices/baseline.jsonl`: 물가지수용 최초 가격 상태
- `data/history/shop-prices/events/{YYYY-MM}.jsonl`: 상품 변화와 매장별 수집 관측 기록
- `public/data/search-index.json`: 브라우저 검색용 데이터
- `public/data/home.json`: 홈페이지 미리보기 데이터
- `public/data/categories/{category}.json`: 카테고리별 데이터

한 매장이 실패하면 그 매장의 이전 정상 데이터는 유지하고 다른 매장은 정상적으로 갱신합니다.
