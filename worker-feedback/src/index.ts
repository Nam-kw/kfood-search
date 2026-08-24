/**
 * 신고 접수 Worker. 본 사이트(korea-in-uae)와 분리돼 있다.
 *
 * 여기가 죽거나 공격받아도 카탈로그 사이트는 영향을 받지 않는다.
 * 브라우저가 보낸 shop·category·confidence·version 은 저장만 하고 믿지 않는다.
 * 승인할 때 rid 로 현재 데이터를 다시 조회해 검증한다.
 */

export interface Env {
  DB: D1Database;
  TURNSTILE_SECRET: string;
  REPORTER_HASH_SECRET: string;
  /** 로컬 E2E 전용. `wrangler dev` 의 .dev.vars 와 env.preview 에만 있다. */
  EXTRA_ORIGIN?: string;
  /** Turnstile 이 돌아도 되는 hostname. 공백 구분. production 은 공식 도메인뿐. */
  TURNSTILE_HOSTNAMES?: string;
  /** Cloudflare 공개 시험 키를 쓰는 preview 에만 `1`. production 에는 없다. */
  TURNSTILE_TEST_MODE?: string;
}

// 부분 일치를 쓰지 않는다. evil-korea-in-uae.com 이 통과하면 안 된다.
const ALLOWED_ORIGINS = new Set([
  "https://korea-in-uae.com",
  "https://www.korea-in-uae.com",
]);

// non_halal 은 category override 로 처리할 수 없다. 긴급 경로가 갖춰지기
// 전까지 폼에 노출하지 않는다.
const ISSUE_TYPES = new Set([
  // missing_category 는 기존 신고와 운영 명령의 하위 호환을 위해 유지한다.
  "wrong_category", "missing_category", "wrong_price", "wrong_availability",
  "wrong_name", "wrong_image", "other",
]);

const CATEGORIES = new Set([
  "noodles", "rice-grains-flour", "sauces-seasonings", "kimchi-sides",
  "ready-meals", "snacks-bakery-desserts", "beverages", "produce",
  "tofu-dairy-eggs", "meat", "seafood-fishcake-dried", "seaweed",
  "household-kitchen", "beauty-personal-care", "lifestyle-stationery",
]);

const COMMENT_MAX = 200;
const HOURLY_LIMIT = 5;

// 위젯이 이 action 으로 발급한 토큰만 받는다. 다른 화면에서 받은 토큰을
// 여기로 가져오는 것을 막는다.
const TURNSTILE_ACTION = "product_report";
const TOKEN_MAX = 2048;
const SITEVERIFY_TIMEOUT_MS = 5000;

/** 배포에는 EXTRA_ORIGIN 이 없다. 로컬 시험 때만 하나가 더 늘어난다. */
function allowed(origin: string | null, env: Env): origin is string {
  if (!origin) return false;
  return ALLOWED_ORIGINS.has(origin) || (!!env.EXTRA_ORIGIN && origin === env.EXTRA_ORIGIN);
}

function json(body: unknown, status: number, origin: string | null, env?: Env): Response {
  const headers: Record<string, string> = { "content-type": "application/json" };
  if (origin && env && allowed(origin, env)) {
    headers["access-control-allow-origin"] = origin;
    headers["vary"] = "origin";
  }
  return new Response(JSON.stringify(body), { status, headers });
}

/** 같은 출처의 경로만 남긴다. 전체 URL 을 그대로 믿지 않는다. */
export function samePath(raw: unknown, env: Env): string | null {
  if (typeof raw !== "string" || raw.length > 2048) return null;
  let parsed: URL;
  try {
    parsed = new URL(raw);
  } catch {
    return null;
  }
  if (!allowed(parsed.origin, env)) return null;
  return parsed.pathname + parsed.search;
}

/** 날짜 + IP 를 서버 비밀키로 HMAC 한다. 원문 IP 는 어디에도 남기지 않는다. */
export async function reporterHash(secret: string, day: string, ip: string): Promise<string> {
  const key = await crypto.subtle.importKey(
    "raw", new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" }, false, ["sign"],
  );
  const mac = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(`${day}|${ip}`));
  return [...new Uint8Array(mac)].map((b) => b.toString(16).padStart(2, "0")).join("");
}

type SiteverifyOutcome = {
  success?: boolean;
  action?: string;
  hostname?: string;
  "error-codes"?: string[];
  metadata?: { result_with_testing_key?: boolean };
};

/**
 * Turnstile 검증. 의심스러우면 통과시키지 않는다(fail-closed).
 *
 * success 만 보면 부족하다. 같은 sitekey 로 다른 화면·다른 호스트에서 받은
 * 토큰이 그대로 통한다. action 과 hostname 을 함께 본다.
 */
async function verifyTurnstile(env: Env, token: unknown, ip: string): Promise<boolean> {
  if (typeof token !== "string" || !token || token.length > TOKEN_MAX) return false;

  const body = new FormData();
  body.append("secret", env.TURNSTILE_SECRET);
  body.append("response", token);
  body.append("remoteip", ip);

  let response: Response;
  try {
    response = await fetch(
      "https://challenges.cloudflare.com/turnstile/v0/siteverify",
      { method: "POST", body, signal: AbortSignal.timeout(SITEVERIFY_TIMEOUT_MS) },
    );
  } catch {
    // 시간 초과·네트워크 실패. 통과시키지 않는다.
    return false;
  }
  if (!response.ok) return false;

  let outcome: SiteverifyOutcome;
  try {
    outcome = (await response.json()) as SiteverifyOutcome;
  } catch {
    return false;
  }
  if (outcome.success !== true) return false;

  // 공개 시험 키의 현재 응답에는 action 이 없고 hostname 은 example.com 이다.
  // production 검사를 느슨하게 하지 않고, preview 에서 시험 키 표시를 확인한다.
  if (env.TURNSTILE_TEST_MODE === "1") {
    return outcome.metadata?.result_with_testing_key === true;
  }
  if (outcome.action !== TURNSTILE_ACTION) return false;

  // 허용 hostname 을 설정하지 않았으면 검사할 근거가 없다. 열어두지 않는다.
  const allowedHosts = (env.TURNSTILE_HOSTNAMES || "").split(/\s+/).filter(Boolean);
  if (!allowedHosts.length) return false;
  return typeof outcome.hostname === "string" && allowedHosts.includes(outcome.hostname);
}

export default {
  async fetch(request: Request, env: Env): Promise<Response> {
    const origin = request.headers.get("origin");
    if (request.method === "OPTIONS") {
      return allowed(origin, env)
        ? new Response(null, {
            status: 204,
            headers: {
              "access-control-allow-origin": origin,
              "access-control-allow-methods": "POST",
              "access-control-allow-headers": "content-type",
              "vary": "origin",
            },
          })
        : new Response(null, { status: 403 });
    }
    if (request.method !== "POST" || new URL(request.url).pathname !== "/reports") {
      return json({ error: "not_found" }, 404, origin, env);
    }
    if (!allowed(origin, env)) {
      return json({ error: "origin_not_allowed" }, 403, origin, env);
    }

    let payload: Record<string, unknown>;
    try {
      payload = (await request.json()) as Record<string, unknown>;
    } catch {
      return json({ error: "bad_json" }, 400, origin, env);
    }

    const rid = payload.rid;
    const issueType = payload.issue_type;
    const suggested = payload.suggested_category ?? null;
    const comment = payload.comment ?? null;

    if (typeof rid !== "string" || !rid || rid.length > 200) {
      return json({ error: "bad_rid" }, 400, origin, env);
    }
    if (typeof issueType !== "string" || !ISSUE_TYPES.has(issueType)) {
      return json({ error: "bad_issue_type" }, 400, origin, env);
    }
    if (suggested !== null && (typeof suggested !== "string" || !CATEGORIES.has(suggested))) {
      return json({ error: "bad_category" }, 400, origin, env);
    }
    if (comment !== null && (typeof comment !== "string" || comment.length > COMMENT_MAX)) {
      return json({ error: "bad_comment" }, 400, origin, env);
    }

    const ip = request.headers.get("cf-connecting-ip") ?? "0.0.0.0";
    if (!(await verifyTurnstile(env, payload.turnstile_token, ip))) {
      return json({ error: "turnstile_failed" }, 400, origin, env);
    }

    const now = new Date();
    const day = now.toISOString().slice(0, 10);
    const hash = await reporterHash(env.REPORTER_HASH_SECRET, day, ip);
    // rate limit 은 IP 기준, 중복 차단은 상품·유형까지 본다. 둘을 섞으면
    // 시간당 건수를 셀 수 없다.
    const dedupe = await reporterHash(env.REPORTER_HASH_SECRET, day, `${ip}|${rid}|${issueType}`);

    const hourAgo = new Date(now.getTime() - 3600_000).toISOString();
    const recent = await env.DB.prepare(
      "SELECT COUNT(*) AS n FROM reports WHERE reporter_hash = ? AND created_at >= ?",
    ).bind(hash, hourAgo).first<{ n: number }>();
    if ((recent?.n ?? 0) >= HOURLY_LIMIT) {
      return json({ error: "rate_limited" }, 429, origin, env);
    }

    const asSubmitted = JSON.stringify({
      shop: payload.shop ?? null,
      current_category: payload.current_category ?? null,
      confidence: payload.confidence ?? null,
      classifier_version: payload.classifier_version ?? null,
    });

    try {
      await env.DB.prepare(
        `INSERT INTO reports
           (created_at, rid, as_submitted, page_path, issue_type,
            suggested_category, comment, reporter_hash, dedupe_key, status)
         VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'new')`,
      ).bind(
        now.toISOString(), rid, asSubmitted, samePath(payload.page_url, env),
        issueType, suggested, comment, hash, dedupe,
      ).run();
    } catch (error) {
      // UNIQUE(dedupe_key) 위반. 같은 신고를 두 번 세지 않는다.
      if (String(error).includes("UNIQUE")) {
        return json({ ok: true, duplicate: true }, 200, origin, env);
      }
      throw error;
    }
    return json({ ok: true }, 201, origin, env);
  },
};
