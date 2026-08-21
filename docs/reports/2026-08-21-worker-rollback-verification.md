# 시험 도메인 Worker 롤백 경로 검증

**2026-08-21 · `test.korea-in-uae.com` · 코드 변경 없음**

`deploy-site` 액션의 rollback 경로는 한 번도 실행된 적이 없었다. 스모크가 실패한
적이 없어서다. 공식 도메인을 Worker 로 넘기기 전에 되돌리기가 실제로 되는지
확인했다. 결과는 **통과**다.

## 결론

```
① wrangler rollback 이 비대화형으로 성공하는가        통과
② 되돌린 버전이 Worker 정적 자산까지 복원하는가        통과
③ 복구가 확실히 되는가                              통과
```

②가 이번 검증의 핵심이었다. **R2 이미지는 자산 복원의 증거가 되지 않는다** —
사진은 별도 호스트에서 계속 서비스되므로 Worker 자산이 깨져도 그대로 뜬다.
wrangler 자신이 롤백 시 이 점을 경고한다.

> Rolling back to a previous deployment will not rollback any of the bound
> resources (Durable Object, D1, R2, KV, etc).

그래서 HTML 이 참조하는 JS·CSS 를 **매 시점 새로 파싱해** 상태 코드를 확인했다.
청크 해시는 빌드마다 달라지므로 이전 목록을 재사용하면 검증이 성립하지 않는다.

## 버전 이동

```
롤백 전   8b53c468-2e72-453c-9df7-8e20159de50b  2026-08-21T08:45:11Z
          deploy d6d0dff1e6f3e7f4beacd5a1df5a718298ce61af
롤백 후   9d61632a-48bd-4d8a-8f38-808c1a084d34  2026-08-21T10:29:09Z
          rollback path verification
복구 후   8b53c468-2e72-453c-9df7-8e20159de50b  2026-08-21T10:32:25Z
          restore after rollback path verification
```

시험 도메인이 어제 데이터를 서비스한 시간은 **약 3분 16초**다.
세 시점 모두 `wrangler deployments list --json` 출력으로 확인했다. 사람이 CLI
문구를 잘못 읽을 여지를 없애기 위해서다.

롤백·복구 모두 **전체 version ID 를 명시**했다. 인자를 생략하면 "직전 버전"
선택 규칙에 의존하게 되는데, 그 규칙 자체가 검증 대상이 아니다.

## 데이터 날짜

`/category` 응답에 담긴 수집 타임스탬프. 모든 확인 요청에 캐시 방지
쿼리스트링과 `Cache-Control: no-cache` 를 붙였다.

```
롤백 전   2026-08-21T08:35:18Z
롤백 후   2026-08-20T01:51:34Z     ← 어제 데이터로 돌아감
복구 후   2026-08-21T08:35:18Z     ← 정확히 복귀
```

## 정적 자산

세 시점 모두 HTML 이 참조하는 자산 **10개가 전부 200**이었다.

롤백 시점에 두 청크의 해시가 실제로 바뀌었다. 옛 빌드의 자산이 서비스되고
있었다는 뜻이며, 이것이 ②의 직접 증거다.

```
                    롤백 전 / 복구 후              롤백 후
index               index-Dw8oyBis.js            index-CO1PZKbj.js
layout-segment      …-nBYMh-F7.js                …-bjhHwnny.js
나머지 8개           동일                          동일
```

## Playwright smoke

```
롤백 후   4 passed / 1 failed
복구 후   4 passed / 1 failed     ← 동일
```

실패한 것은 `구매 목록에 담긴다` 하나이며, **롤백 전후가 같으므로 롤백과
무관하다.** 원인은 아래에 따로 적는다.

롤백 직전 시점의 smoke 는 실행하지 않았다. 복구 후 실행이 같은 버전
(`8b53c468…`)을 대상으로 하므로 비교 근거는 성립한다.

## 이번 검증에서 함께 발견한 별개 문제

**검색 결과로 이동한 직후 약 1초 동안 "구매 목록에 담기" 클릭이 사라진다.**
하이드레이션 전이라 핸들러가 붙어 있지 않은데 버튼은 이미 눌리는 것처럼 보인다.

배포된 시험 도메인에서 재현했다.

```
검색 이동 후 즉시 클릭    카운트 0    localStorage 비어 있음
1초 대기 후 클릭         카운트 1
3초 대기 후 클릭         카운트 1
```

`/search?q=…` 로 직접 들어가면 재현되지 않는다. 홈에서 검색 폼을 제출해
이동하는 경로에서만 나온다. 3회 반복 모두 동일했다.

테스트 결함이 아니라 **실제 사용자에게도 일어나는 일**이다. smoke 가 CI 에서
초록이었던 것은 `retries: 1` 때문일 가능성이 높다.

`e2e/smoke.spec.ts:53` 의 `구매 목록에 담긴다` 가 이 문제를 잡고 있다.
수정은 이 보고서의 범위가 아니며 별도로 다룬다.

## 남는 위험

**CI 토큰의 rollback 권한은 이 검증으로 증명되지 않았다.** 로컬은 OAuth 토큰,
GitHub Actions 는 `CLOUDFLARE_API_TOKEN` 이다. CI 토큰이 매일 deploy 에
성공하고 있으므로 rollback 만 막힐 가능성은 낮지만 확인된 것은 아니다.

이 항목은 공식 도메인 전환 시점까지 관측 대상으로 남긴다.

## 건드리지 않은 것

```
korea-in-uae.com (공식)     OpenAI Sites 수동 배포본. 그대로
R2 / images.korea-in-uae.com
GitHub 워크플로 파일          배선은 읽어서 판정했고 바꿀 것이 없다
```

액션의 배선은 코드로 확인했으며 의도대로다.

```
스모크 실패 → continue-on-error 로 계속 → steps.smoke.outcome == 'failure'
→ wrangler rollback → exit 1 로 job 실패
```
