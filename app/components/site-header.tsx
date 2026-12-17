"use client";

import { ShoppingBasket } from "lucide-react";
import { useEffect, useState } from "react";
import { LIST_EVENT, readStoredList } from "@/app/lib/catalog";
import { WhatsNewNotice } from "./whats-new-notice";

export function SiteHeader() {
  const [count, setCount] = useState(0);

  useEffect(() => {
    const update = () => setCount(readStoredList().length);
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
      <a className="brand" href="/">Korea in UAE</a>
      <div className="header-actions">
        <a className="list-link" href="/list"><ShoppingBasket size={17} /><span>구매 목록</span><b>{count}</b></a>
      </div>
      <WhatsNewNotice />
    </header>
  );
}
