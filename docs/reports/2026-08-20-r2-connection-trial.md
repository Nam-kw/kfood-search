# R2 연결 검증 — 10장 시험

검증일: 2026-08-20
결론: **통과.** 상품 이미지를 R2 에 content-addressed 객체로 저장하고
`images.korea-in-uae.com` 으로 서비스하는 경로가 실제로 동작한다.

## 왜 10장부터 했나

이 프로젝트는 Cloudflare 계정 설정에서 한 번 막힌 적이 있다
(`2026-08-19-cloudflare-deploy-attempt.md` — workers.dev 서브도메인 등록 실패).

그래서 **가장 불확실한 구간을 맨 앞에 두고 작게 확인**했다. 4,840장 전량 업로드와
파이프라인 개편을 먼저 벌였다면, 도메인 연결에서 막혔을 때 전부 대기 상태가 됐을 것이다.

## 구성

```
계정      511b0ccd26ea2edb79d1dd62beefbdde   (korea-in-uae.com 존과 같은 계정)
버킷      korea-in-uae-images  Standard  Eastern Europe (EEUR)
키 규칙   images/{shop}/{content_hash}.webp
공개 주소  https://images.korea-in-uae.com
인증      wrangler OAuth (Phase 1 한정. 대량 업로드용 boto3 키는 별도)
```

매장 6곳에서 골고루 10장을 골라 올렸다.

## 확인한 것

### 1. `--remote` 가 실제로 원격에 갔는가 ★

wrangler 4 는 `r2 object put` 의 기본 대상이 **로컬 Miniflare** 다.
`--remote` 를 빠뜨리면 **실패하지 않고 성공한 척한다.** 그래서 세 갈래로 확인했다.

```
업로드            10장 Upload complete
원격에서 되받기     wrangler r2 object get --remote → 원본과 바이트 동일
로컬 저장소 확인    .wrangler 안의 R2 파일 0개    ← --remote 누락이었으면 여기 남았다
```

### 2. content-addressed 무결성

받은 파일의 SHA-256 이 **객체 키와 같고 로컬 원본과도 같은지** 10장 전부 확인했다.

```
받은 파일 해시 = 객체 키 = 로컬 원본 해시     10 / 10
```

원본 바이트 비교보다 이 확인이 낫다. content-addressed 구조가 깨지면 바로 드러난다.

### 3. 응답 헤더

```
Content-Type    image/webp
Cache-Control   public,max-age=31536000,immutable
```

`immutable` 은 content-addressed 라서 가능하다. 내용이 바뀌면 주소가 바뀌므로
1년 캐시를 걸어도 낡은 사진이 남지 않는다.

### 4. CSP 확인

앱 코드와 라이브 응답 어디에도 `Content-Security-Policy` 가 없다.
외부 도메인 이미지가 차단될 여지가 없다.

### 5. 카드 렌더 — 세 경우 전부

실제 앱을 빌드해 브라우저에서 확인했다.

| 경우 | `<img>` | 결과 |
|---|---|---|
| `im` 없음 | 없음 | 중립 아이콘 |
| R2 정상 | `loaded=true`, `display=block` | 사진 표시 |
| R2 404 | `loaded=false`, `display=none` | **중립 아이콘으로 대체** |

깨진 주소에서 브라우저 기본 "깨진 이미지" 표시가 아니라 의도한 fallback 이 나왔다.
`onError` 핸들러가 절대 주소에서도 그대로 동작한다.

### 6. 캐시

한 번도 부르지 않은 객체를 새로 올려 확인했다.

```
1회차   MISS
2회차   HIT  age: 0
3회차   HIT  age: 1
```

버킷이 동유럽(EEUR)에 잡혔지만 **첫 요청만 원본까지 가고 그 뒤로는 엣지가 받는다.**
`cf-ray` 접미사가 `LYS`(리옹)였다. UAE 사용자는 가까운 엣지를 쓴다.
따라서 버킷 위치를 지금 바꿀 이유가 없다.

### 7. `r2.dev` 비활성화

시험이 끝난 뒤 Public Development URL 을 껐다.

```
pub-732d8b54….r2.dev        401
images.korea-in-uae.com     200
```

`r2.dev` 는 캐시·WAF·봇 관리가 없고 개발용 속도 제한이 걸린다.
같은 파일에 보호되는 경로와 안 되는 경로가 공존하는 상태를 남기지 않는다.

## 부수적으로 확인된 것

- **커스텀 도메인 연결은 Workers 때와 다른 경로다.** 지난번 `No zones match` 로 막혔던 것은
  Workers 쪽 UI 였고, R2 Settings → Custom Domains 는 도메인 이름만 넣으면
  DNS 레코드와 인증서를 Cloudflare 가 자동으로 만든다. 몇 분 만에 Active 가 됐다
- **버킷 내용은 커스텀 도메인을 통해 전부 공개된다.** 이 버킷에 비공개 파일을 섞지 않는다.
  manifest 를 저장소에 두기로 한 결정이 이 점에서도 맞다
- wrangler OAuth 는 권한을 쪼개 받지 않는다. 25개(결제 정보 읽기 포함)를 통째로 받는다.
  Phase 3 의 boto3 업로드는 **버킷 한정 R2 토큰**을 쓴다

## 재현

```bash
npx wrangler r2 object put \
  korea-in-uae-images/images/{shop}/{sha256}.webp \
  --file=public/images/{shop}/{product_id}.webp \
  --content-type=image/webp \
  --cache-control="public,max-age=31536000,immutable" \
  --remote

curl -sI https://images.korea-in-uae.com/images/{shop}/{sha256}.webp
```

## 다음

Phase 2 — `scraper/image_fetch.py`(이미지 전용 안전 다운로더)와 manifest 구현.
계약은 `product-images.md` 를 따른다.

시험 업로드한 11개 객체는 버킷에 남아 있다. Phase 2.5 bootstrap 이
같은 키로 다시 계산하므로 중복 없이 흡수된다.
