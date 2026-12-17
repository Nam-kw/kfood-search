"use client";

import { Sparkles, X } from "lucide-react";
import { useEffect, useState } from "react";
import { WHATS_NEW, WHATS_NEW_STORAGE_KEY } from "@/app/lib/whats-new";

function readSeen(): string | null {
  try {
    return window.localStorage.getItem(WHATS_NEW_STORAGE_KEY);
  } catch {
    return null;
  }
}

/**
 * 손님마다 업데이트 버전당 한 번만 보이는 작은 알림.
 * 화면 아래에 떠 있고 검색이나 다른 버튼을 막지 않습니다.
 * 닫으면 그 버전은 다시 보이지 않고, whats-new.ts 의 version 이 바뀌면 다시 보입니다.
 */
export function WhatsNewNotice() {
  const [open, setOpen] = useState(false);

  useEffect(() => {
    if (readSeen() !== WHATS_NEW.version) setOpen(true);
  }, []);

  useEffect(() => {
    if (!open) return;
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") dismiss();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  function dismiss() {
    try {
      window.localStorage.setItem(WHATS_NEW_STORAGE_KEY, WHATS_NEW.version);
    } catch {
      // 저장할 수 없는 브라우저에서는 이번 화면에서만 닫힙니다.
    }
    setOpen(false);
  }

  if (!open) return null;

  return (
    <aside className="whats-new" role="region" aria-labelledby="whats-new-title">
      <div className="whats-new-head">
        <Sparkles size={16} aria-hidden="true" />
        <strong id="whats-new-title">{WHATS_NEW.title}</strong>
        <button type="button" className="whats-new-x" onClick={dismiss} aria-label="알림 닫기"><X size={16} /></button>
      </div>
      <ul>
        {WHATS_NEW.items.map((item) => <li key={item}>{item}</li>)}
      </ul>
      <button type="button" className="whats-new-ok" onClick={dismiss}>확인했어요</button>
    </aside>
  );
}
