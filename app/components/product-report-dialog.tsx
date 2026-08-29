"use client";

import { X } from "lucide-react";
import { useEffect, useId, useRef } from "react";
import { createPortal } from "react-dom";
import { displayProductName, type Product } from "@/app/lib/catalog";
import type { ReportConfig } from "@/app/lib/report";
import { ReportForm } from "@/app/report/report-form";

type ProductReportDialogProps = {
  product: Product;
  shopName: string;
  config: ReportConfig;
  onClose: () => void;
};

export function ProductReportDialog({ product, shopName, config, onClose }: ProductReportDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const current = dialog.current;
    if (!current) return;
    current.showModal();
    return () => {
      if (current.open) current.close();
    };
  }, []);

  if (typeof document === "undefined") return null;

  return createPortal(
    <dialog
      ref={dialog}
      className="report-dialog"
      aria-labelledby={titleId}
      onClose={onClose}
      onClick={(event) => {
        if (event.target === event.currentTarget) dialog.current?.close();
      }}
    >
      <div className="report-sheet">
        <header className="report-sheet-header">
          <div>
            <p>상품 정보 신고</p>
            <h2 id={titleId}>어떤 정보가 잘못됐나요?</h2>
          </div>
          <button type="button" aria-label="신고 창 닫기" onClick={() => dialog.current?.close()}>
            <X size={19} aria-hidden="true" />
          </button>
        </header>
        <p className="report-product"><span>{shopName}</span>{displayProductName(product)}</p>
        <ReportForm
          rid={product.rid}
          endpoint={config.endpoint}
          sitekey={config.sitekey}
          classifierVersion={config.classifierVersion}
          onClose={() => dialog.current?.close()}
        />
      </div>
    </dialog>,
    document.body,
  );
}
