-- 신고 저장소. 본 사이트와 분리된 Worker 가 쓴다.
-- 재실행해도 안전해야 한다 (CI 와 로컬에서 여러 번 돈다).

CREATE TABLE IF NOT EXISTS reports (
  id                 INTEGER PRIMARY KEY AUTOINCREMENT,
  created_at         TEXT NOT NULL,

  -- 브라우저가 보낸 값. 참고용이며 판단에 쓰지 않는다.
  -- 승인할 때 rid 로 현재 데이터를 다시 조회해 검증한다.
  rid                TEXT NOT NULL,
  as_submitted       TEXT NOT NULL,        -- JSON: shop·category·confidence·version
  page_path          TEXT,                 -- 동일 출처의 경로만. 전체 URL 을 믿지 않는다

  -- 사용자가 입력한 값
  issue_type         TEXT NOT NULL,
  suggested_category TEXT,
  comment            TEXT,

  -- 스팸 방지 전용. 24시간 뒤 NULL 로 비운다. 원문 IP 는 저장하지 않는다.
  reporter_hash      TEXT,
  dedupe_key         TEXT,

  status             TEXT NOT NULL DEFAULT 'new',
  status_changed_at  TEXT,
  resolution_note    TEXT
);

-- 같은 사람이 같은 상품의 같은 문제를 하루에 여러 번 넣지 못하게 한다.
CREATE UNIQUE INDEX IF NOT EXISTS reports_dedupe ON reports(dedupe_key)
  WHERE dedupe_key IS NOT NULL;

-- 운영 조회 경로: 상태별 큐 · 최신순 · 시간당 건수 세기
CREATE INDEX IF NOT EXISTS reports_status     ON reports(status, created_at);
CREATE INDEX IF NOT EXISTS reports_created_at ON reports(created_at);
CREATE INDEX IF NOT EXISTS reports_reporter   ON reports(reporter_hash, created_at);
