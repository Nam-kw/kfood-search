"use client";

import { Menu, ShoppingBasket, X } from "lucide-react";
import { useEffect, useState } from "react";
import { LIST_EVENT, readStoredList } from "@/app/lib/catalog";

export function SiteHeader() {
  const [count, setCount] = useState(0);
  const [menuOpen, setMenuOpen] = useState(false);
  // 하이드레이션 전에는 메뉴 버튼이 눌려도 아무 일도 일어나지 않는다.
  const [ready, setReady] = useState(false);

  useEffect(() => {
    const update = () => setCount(readStoredList().length);
    update();
    setReady(true);
    window.addEventListener(LIST_EVENT, update);
    window.addEventListener("storage", update);
    return () => {
      window.removeEventListener(LIST_EVENT, update);
      window.removeEventListener("storage", update);
    };
  }, []);

  return (
    <header className="site-header">
      <a className="brand" href="/">Korea in UAE</a>
      <nav className="main-nav" aria-label="주요 메뉴">
        <a href="/">한인마트</a>
        <a href="/living-cost">생활물가</a>
        <a href="/data-guide">데이터 안내</a>
      </nav>
      <div className="header-actions">
        <a className="list-link" href="/list"><ShoppingBasket size={17} /><span>구매 목록</span><b>{count}</b></a>
        <button className="menu-button" type="button" aria-label={menuOpen ? "메뉴 닫기" : "메뉴 열기"} aria-expanded={menuOpen} disabled={!ready} onClick={() => setMenuOpen((open) => !open)}>
          {menuOpen ? <X size={19} /> : <Menu size={19} />}
        </button>
      </div>
      {menuOpen && (
        <nav className="mobile-nav" aria-label="모바일 메뉴">
          <a href="/" onClick={() => setMenuOpen(false)}>한인마트</a>
          <a href="/living-cost" onClick={() => setMenuOpen(false)}>생활물가</a>
          <a href="/data-guide" onClick={() => setMenuOpen(false)}>데이터 안내</a>
        </nav>
      )}
    </header>
  );
}
