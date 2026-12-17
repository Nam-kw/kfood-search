/**
 * 처음 화면을 열었을 때 보여 주는 "새로 바뀐 점" 알림의 내용입니다.
 *
 * 새 기능을 알릴 때는 이 파일만 고치면 됩니다.
 * - items 를 새 내용으로 바꾸고
 * - version 을 새 값(보통 날짜)으로 바꿉니다.
 * version 이 바뀌어야 이미 닫은 손님에게도 다시 한 번 보입니다.
 * 실제로 사이트에 반영된 것만 적습니다.
 */
export const WHATS_NEW = {
  version: "2026-12-17",
  title: "새로 바뀐 점",
  items: [
    "1004 Gourmet와 ASAK 상품은 카드의 '장바구니에 담기'를 누르면 그 매장 장바구니에 바로 담겨요.",
    "상품마다 '가격 변화 보기'를 누르면 지난 가격 흐름과 지금이 싼 때인지 볼 수 있어요.",
    "매장 가격을 다시 매일 새로 확인하고 있어요."
  ]
} as const;

export const WHATS_NEW_STORAGE_KEY = "korea-in-uae-whats-new-seen";
