"use client";

import Script from "next/script";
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

type ReportFormProps = {
  rid: string;
  endpoint: string;
  sitekey: string;
  classifierVersion: string;
  onClose?: () => void;
};

// 논할랄은 처리·저장·긴급 알림 계약이 아직 없다. 열면 접수만 되고 처리가 안 된다.
// 가격·품절·상품명은 매장 데이터를 그대로 옮긴 값이라 우리 쪽 오류가 거의
// 없다. 늦을 뿐이다. 고를 것이 많으면 신고 자체를 안 하게 되므로 우리가
// 실제로 고칠 수 있는 것만 남기고 나머지는 `기타` 로 받는다.
const ISSUE_TYPES: Array<{ id: string; label: string }> = [
  { id: "wrong_category", label: "카테고리" },
  { id: "non_halal", label: "할랄 표시" },
  { id: "wrong_image", label: "사진" },
  { id: "other", label: "기타" },
];

export function ReportForm({ rid, endpoint, sitekey, classifierVersion, onClose }: ReportFormProps) {
  const widget = useRef<HTMLDivElement>(null);
  const [widgetState, setWidgetState] = useState<"loading" | "ready" | "failed">("loading");
  // 스크립트가 실린 것과 토큰이 발급된 것은 다르다. 토큰 없이 보내면 서버가 400 이다.
  const [token, setToken] = useState<string | null>(null);
  // reset 하려면 render 가 돌려준 id 가 있어야 한다. 토큰은 한 번 쓰면 끝이다.
  const widgetId = useRef<string | undefined>(undefined);

  useEffect(() => {
    // 이미 실려 있으면 Script 의 load 이벤트가 다시 오지 않을 수 있다. 전역 객체로 판정한다.
    if (turnstileApi()) {
      setWidgetState("ready");
    }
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
      // 평소에는 보이지 않고 Cloudflare 가 추가 확인이 필요하다고 판단할 때만 나타난다.
      appearance: "interaction-only",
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
  const [comment, setComment] = useState("");
  const [state, setState] = useState<"idle" | "sending" | "done" | "error">("idle");

  if (!rid) {
    return <p>어떤 상품인지 알 수 없어요. 상품 카드에서 다시 시도해 주세요.</p>;
  }
  if (state === "done") {
    return (
      <div className="report-success" data-state="done" aria-live="polite">
        <strong>알려주셔서 감사해요</strong>
        <p>확인 후 상품 정보에 반영할게요.</p>
        {onClose ? <button type="button" onClick={onClose}>닫기</button> : <a href="/">홈으로</a>}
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
          suggested_category: null,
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
    <form className="report-form" onSubmit={submit} data-state={state}>
      <Script
        src={`${TURNSTILE_SCRIPT}?render=explicit`}
        strategy="afterInteractive"
        onReady={() => setWidgetState("ready")}
        onError={() => setWidgetState("failed")}
      />

      <fieldset className="report-reasons">
        <legend className="sr-only">잘못된 정보 종류</legend>
        {ISSUE_TYPES.map((type) => (
          <label key={type.id}>
            <input
              type="radio"
              name="issue_type"
              value={type.id}
              checked={issueType === type.id}
              onChange={() => setIssueType(type.id)}
            />
            <span>{type.label}</span>
          </label>
        ))}
      </fieldset>

      <label className="report-comment">
        <span>조금 더 알려주실 내용이 있나요? <small>선택</small></span>
        <textarea
          maxLength={200}
          value={comment}
          onChange={(event) => setComment(event.target.value)}
          placeholder="예: 가격이 AED 12.50으로 표시돼요"
        />
      </label>

      <div className="report-turnstile" ref={widget} />
      {widgetState === "loading" && <p className="report-security"><small>보안 확인을 준비하는 중이에요.</small></p>}
      {widgetState === "ready" && !token && (
        <p className="report-security"><small>보안 확인 중이에요. 추가 확인이 필요할 때만 화면에 표시돼요.</small></p>
      )}
      {widgetState === "failed" && (
        <p className="report-error" role="alert">보안 확인을 불러오지 못했어요. 잠시 뒤 다시 시도해 주세요.</p>
      )}

      {/* 이름·이메일·연락처는 받지 않는다. 입력란 자체를 두지 않는다. */}
      <p className="report-privacy"><small>이름이나 연락처는 받지 않아요.</small></p>

      <button className="report-submit" type="submit" disabled={state === "sending" || !token}>
        {state === "sending" ? "보내는 중" : "보내기"}
      </button>
      {state === "error" && <p className="report-error" role="alert">보내지 못했어요. 잠시 뒤 다시 시도해 주세요.</p>}
    </form>
  );
}
