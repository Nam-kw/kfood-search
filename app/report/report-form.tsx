"use client";

import { useEffect, useRef, useState } from "react";

const TURNSTILE_SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js";

type TurnstileApi = {
  render: (el: HTMLElement, options: Record<string, unknown>) => string | undefined;
  reset: (widgetId?: string) => void;
};

// 서버가 이 action 으로 발급된 토큰만 받는다.
const TURNSTILE_ACTION = "product_report";

function turnstileApi(): TurnstileApi | undefined {
  return (window as unknown as { turnstile?: TurnstileApi }).turnstile;
}

type Category = { id: string; ko: string; en: string };

type ReportFormProps = {
  rid: string;
  endpoint: string;
  sitekey: string;
  classifierVersion: string;
  categories: Category[];
};

// 논할랄은 처리·저장·긴급 알림 계약이 아직 없다. 열면 접수만 되고 처리가 안 된다.
const ISSUE_TYPES: Array<{ id: string; label: string }> = [
  { id: "wrong_category", label: "카테고리가 잘못됐어요" },
  { id: "missing_category", label: "카테고리가 없어요" },
  { id: "other", label: "그 밖의 문제" },
];

export function ReportForm({ rid, endpoint, sitekey, classifierVersion, categories }: ReportFormProps) {
  const widget = useRef<HTMLDivElement>(null);
  const [widgetState, setWidgetState] = useState<"loading" | "ready" | "failed">("loading");
  // 스크립트가 실린 것과 토큰이 발급된 것은 다르다. 토큰 없이 보내면 서버가 400 이다.
  const [token, setToken] = useState<string | null>(null);
  // reset 하려면 render 가 돌려준 id 가 있어야 한다. 토큰은 한 번 쓰면 끝이다.
  const widgetId = useRef<string | undefined>(undefined);

  useEffect(() => {
    // 이미 실려 있으면 load 이벤트가 다시 오지 않는다. 페이지를 나갔다 들어오면
    // 그 상태로 loading 에 멈춘다. 전역 객체로 판정한다.
    if (turnstileApi()) {
      setWidgetState("ready");
      return;
    }
    const existing = document.querySelector<HTMLScriptElement>(`script[src^="${TURNSTILE_SCRIPT}"]`);
    const script = existing ?? document.createElement("script");
    const onLoad = () => setWidgetState("ready");
    const onError = () => setWidgetState("failed");
    script.addEventListener("load", onLoad);
    script.addEventListener("error", onError);
    if (!existing) {
      script.src = `${TURNSTILE_SCRIPT}?render=explicit`;
      script.async = true;
      script.defer = true;
      document.head.appendChild(script);
    }
    return () => {
      script.removeEventListener("load", onLoad);
      script.removeEventListener("error", onError);
    };
  }, []);

  useEffect(() => {
    if (widgetState !== "ready" || !widget.current || widget.current.childElementCount) return;
    const api = turnstileApi();
    if (!api) {
      setWidgetState("failed");
      return;
    }
    widgetId.current = api.render(widget.current, {
      sitekey,
      action: TURNSTILE_ACTION,
      theme: "light",
      callback: (issued: string) => setToken(issued),
      // 토큰은 몇 분 뒤 만료된다. 만료되면 다시 잠근다.
      "expired-callback": () => setToken(null),
      "error-callback": () => {
        setToken(null);
        setWidgetState("failed");
      },
    });
  }, [widgetState, sitekey]);

  const [issueType, setIssueType] = useState(ISSUE_TYPES[0].id);
  const [suggested, setSuggested] = useState("");
  const [comment, setComment] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "done" | "error">("idle");

  if (!rid) {
    return <p>어떤 상품인지 알 수 없어요. 상품 카드의 &lsquo;정보 수정 제안&rsquo;으로 다시 들어와 주세요.</p>;
  }
  if (state === "done") {
    return (
      <div data-state="done">
        <p>보내주셔서 고맙습니다. 운영자가 확인한 뒤 반영해요.</p>
        <p><a href="/">홈으로</a></p>
      </div>
    );
  }

  // 실패한 요청의 토큰은 이미 소모됐다. 그대로 다시 보내면 서버가 또 막는다.
  const resetWidget = () => {
    setToken(null);
    turnstileApi()?.reset(widgetId.current);
  };

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setState("sending");
    try {
      const response = await fetch(endpoint, {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({
          rid,
          issue_type: issueType,
          suggested_category: suggested || null,
          comment: comment || null,
          page_url: window.location.href,
          classifier_version: classifierVersion,
          turnstile_token: token,
        }),
      });
      if (response.ok) {
        setState("done");
        return;
      }
      setState("error");
      resetWidget();
    } catch {
      setState("error");
      resetWidget();
    }
  };

  return (
    <form onSubmit={submit} data-state={state}>
      <p>상품 번호 <code>{rid}</code></p>

      <fieldset>
        <legend>어떤 문제인가요?</legend>
        {ISSUE_TYPES.map((type) => (
          <label key={type.id}>
            <input
              type="radio"
              name="issue_type"
              value={type.id}
              checked={issueType === type.id}
              onChange={() => setIssueType(type.id)}
            />
            {type.label}
          </label>
        ))}
      </fieldset>

      <label>
        올바른 카테고리 (선택)
        <select
          className="text-gray-900 bg-white"
          value={suggested}
          onChange={(event) => setSuggested(event.target.value)}
        >
          <option value="">모르겠어요</option>
          {categories.map((category) => (
            <option key={category.id} value={category.id}>{category.ko}</option>
          ))}
        </select>
      </label>

      <label>
        설명 (선택, 200자)
        <textarea
          className="text-gray-900 bg-white"
          maxLength={200}
          value={comment}
          onChange={(event) => setComment(event.target.value)}
        />
      </label>

      <div ref={widget} />
      {widgetState === "loading" && <p><small>확인 절차를 불러오는 중이에요.</small></p>}
      {widgetState === "ready" && !token && (
        <p><small>위 확인을 마치면 보낼 수 있어요.</small></p>
      )}
      {widgetState === "failed" && (
        <p role="alert">확인 절차를 불러오지 못했어요. 새로고침해 주세요.</p>
      )}

      {/* 이름·이메일·연락처는 받지 않는다. 입력란 자체를 두지 않는다. */}
      <p><small>개인정보는 받지 않아요. 답장은 드릴 수 없습니다.</small></p>

      <button type="submit" disabled={state === "sending" || !token}>
        {state === "sending" ? "보내는 중" : "보내기"}
      </button>
      {state === "error" && <p role="alert">보내지 못했어요. 잠시 뒤 다시 시도해 주세요.</p>}
    </form>
  );
}
