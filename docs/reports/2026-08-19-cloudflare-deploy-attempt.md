# Cloudflare Workers 자동 배포 시도 기록

검증일: 2026-08-19
결론: **보류.** 배포 단계를 워크플로에서 제거하고 수동 배포를 유지한다.
재개할 때 이 문서의 "다시 시작할 때"부터 읽으면 된다.

## 왜 시도했나

ChatGPT Sites 는 CI 배포 경로를 제공하지 않는다. 공식 문서상 배포는 ChatGPT 웹·데스크톱에서만
가능하다("Sites doesn't have a standalone Codex CLI management view").

그래서 매일 수집한 데이터가 GitHub 까지만 가고 사이트에는 닿지 않는다. 확인 시점에 라이브가
저장소보다 **5시간 반 낡아** 있었다.

```
수집 → 검증 → GitHub 저장   자동
GitHub → 실제 사이트         수동   ← 끊긴 구간
```

데이터가 빌드 타임 정적 import 라 데이터만 바뀌어도 재빌드·재배포가 필요하다.

## 확인한 사실

**이 앱은 이미 Cloudflare Worker 형태다.**
- `worker/index.ts` 가 진입점, `vite.config.ts` 가 `@cloudflare/vite-plugin` 사용
- 빌드가 `dist/server/wrangler.json` 을 생성한다
- `wrangler deploy --dry-run` 통과: 49 모듈, 업로드 2899 KiB / gzip 638 KiB, 바인딩 없음

**실제 업로드까지 성공했다.**
```
Uploaded korea-in-uae (5.56 sec)
Worker Startup Time: 20 ms
```
Cloudflare 대시보드에 Worker `korea-in-uae` 와 버전 `1996f1d4` 가 남아 있다.

## 막힌 지점

업로드는 되지만 **공개할 주소가 없다.**

```
▲ WARNING  You need to register a workers.dev subdomain before publishing
? Would you like to register a workers.dev subdomain now?
🤖 Using fallback value in non-interactive context: no
✘ ERROR    ... register a workers.dev subdomain here
```

- 계정에 `workers.dev` 서브도메인이 등록돼 있지 않다
- 대시보드에서 등록 UI 를 찾지 못했다. `/workers/onboarding` 은 404
- Worker → Domains → Add Domain 에 `test.korea-in-uae.com` 을 넣으면
  `No zones match` 가 나왔다. 그러나 `korea-in-uae.com` 은 같은 계정에 Active 로 존재한다
  (UI 검색이 하위 도메인을 매칭하지 못하는 것으로 보임, 미확인)

## 해결 과정에서 실제로 고친 것들 (되돌리지 않음)

배포와 무관하게 가치가 있어 `main` 에 남긴다.

- **Playwright 브라우저 캐시 + `--with-deps` 제거** — CI 가 30분 타임아웃으로 취소되던 문제.
  원인은 브라우저 다운로드가 아니라 `--with-deps` 의 apt 였다. 필요한 라이브러리는 러너에
  이미 있고 새로 받는 것은 폰트 21 MB 뿐인데 미러가 235 kB/s 로 느렸다.
  **10분 5초 → 10초**
- **봇 push 전 rebase** — 수집·검증에 9분이 걸리는 동안 PR 이 병합돼 push 가 rejected 됐다
- **wrangler 호출에 `timeout` 과 `</dev/null`** — 대화형 프롬프트로 매달리지 않게

## 남겨둔 것

`.github/actions/deploy-site/action.yml` 은 **삭제하지 않았다.** 동작 확인이 끝난 부분이 있다.
- `wrangler deploy` 호출과 로그에서 배포 주소 추출
- 배포 후 `E2E_BASE_URL` 로 스모크 테스트
- 스모크 실패 시 `wrangler rollback`

두 워크플로에서 이 액션을 호출하는 단계만 뺐다. 재개할 때 그 단계만 다시 넣으면 된다.

## 다시 시작할 때

**이미 준비된 것**
- GitHub Secret `CLOUDFLARE_API_TOKEN`, `CLOUDFLARE_ACCOUNT_ID`(`511b0ccd…`) 등록 완료
- Worker `korea-in-uae` 가 계정에 존재

**남은 것은 주소 연결 하나다.** 후보 두 가지:

1. **계정에 `workers.dev` 서브도메인 등록** — 임시 확인용. 등록 UI 위치를 찾아야 한다.
2. **빌드 설정을 패치해 커스텀 도메인 사용** — 대시보드 클릭 없이 끝난다.
   ```json
   "routes": [{"pattern": "test.korea-in-uae.com", "custom_domain": true}],
   "workers_dev": false
   ```
   `wrangler` 가 DNS 와 인증서까지 만든다. 다만 **현재 토큰에 DNS 편집 권한이 없어**
   실패할 수 있다. 그 경우 토큰을 다시 발급해야 한다.

**교훈**: 계정 설정이 필요한 작업은 시작 전에 필요한 항목을 전부 목록으로 확보할 것.
이번에는 토큰 → Account ID → 서브도메인을 실패할 때마다 하나씩 발견해 라운드가 길어졌다.

## 그동안의 배포 계약

수동 배포를 유지한다. `operations.md` 의 배포 절차를 따른다.

배포 후 확인은 자동화돼 있다. 같은 스모크 테스트를 실제 도메인에 재사용할 수 있다.

```bash
E2E_BASE_URL=https://korea-in-uae.com npx playwright test smoke
```
