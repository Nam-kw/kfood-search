export type ReportConfig = {
  endpoint: string;
  sitekey: string;
  classifierVersion: string;
};

/** 접수 주소와 Turnstile 키가 모두 있을 때만 신고 UI를 연다. */
export function reportConfigFromHome(home: unknown): ReportConfig | undefined {
  if (!home || typeof home !== "object" || !("beta" in home)) return undefined;
  const beta = home.beta;
  if (!beta || typeof beta !== "object") return undefined;
  if (!("report_api" in beta) || typeof beta.report_api !== "string" || !beta.report_api) return undefined;
  if (!("turnstile_sitekey" in beta) || typeof beta.turnstile_sitekey !== "string" || !beta.turnstile_sitekey) return undefined;
  return {
    endpoint: beta.report_api,
    sitekey: beta.turnstile_sitekey,
    classifierVersion: "classifier_version" in beta && typeof beta.classifier_version === "string"
      ? beta.classifier_version
      : "",
  };
}
