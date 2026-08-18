"use client";

import Link from "next/link";
import { ChevronDown, Menu, ShoppingBasket, X } from "lucide-react";
import { useEffect, useState } from "react";
import { LIST_EVENT, LIST_STORAGE_KEY, type Product } from "@/app/lib/catalog";

const readCount = () => {
  try {
    return (JSON.parse(localStorage.getItem(LIST_STORAGE_KEY) || "[]") as Product[]).length;
  } catch {
    return 0;
  }
};

export function SiteHeader() {
  const [count, setCount] = useState(0);
  const [menuOpen, setMenuOpen] = useState(false);

  useEffect(() => {
    const update = () => setCount(readCount());
    update();
    window.addEventListener(LIST_EVENT, update);
    window.addEventListener("storage", update);
    return () => {
      window.removeEventListener(LIST_EVENT, update);
      window.removeEventListener("storage", update);
    };
  }, []);

  return (
    <header className="site-header">
      <Link className="brand" href="/">Korea in UAE</Link>
      <nav className="main-nav" aria-label="주요 메뉴">
        <Link href="/">한인마트</Link>
        <Link href="/living-cost">생활물가</Link>
        <Link href="/data-guide">데이터 안내</Link>
      </nav>
      <div className="header-actions">
        <button className="language-button" type="button" aria-label="언어 선택">KO <ChevronDown size={15} /></button>
        <Link className="list-link" href="/list"><ShoppingBasket size={17} /><span>구매 목록</span><b>{count}</b></Link>
        <button className="menu-button" type="button" aria-label={menuOpen ? "메뉴 닫기" : "메뉴 열기"} aria-expanded={menuOpen} onClick={() => setMenuOpen((open) => !open)}>
          {menuOpen ? <X size={19} /> : <Menu size={19} />}
        </button>
      </div>
      {menuOpen && (
        <nav className="mobile-nav" aria-label="모바일 메뉴">
          <Link href="/" onClick={() => setMenuOpen(false)}>한인마트</Link>
          <Link href="/living-cost" onClick={() => setMenuOpen(false)}>생활물가</Link>
          <Link href="/data-guide" onClick={() => setMenuOpen(false)}>데이터 안내</Link>
        </nav>
      )}
    </header>
  );
}
