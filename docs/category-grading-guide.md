# 진단 표본 채점 기준 (1D)

결과를 보기 전에 고정한다. 채점 도중에 기준을 바꾸지 않는다.

```bash
# 1. 표본 생성 — diagnose.csv(전체 열) 와 grading.csv(채점용 16열) 가 나온다
python scripts/category_dry_run.py --diagnose out/diagnose

# 2. grading.csv 의 verdict·expected_category·notes 를 채운다 (사람 또는 다른 AI)

# 3. row_id 로 원본에 합치고 바로 집계한다
python scripts/category_dry_run.py --merge <채점본>.csv --into out/diagnose/diagnose.csv
```

**`row_id` 를 바꾸거나 지우지 않는다.** 병합은 오직 `row_id` 로 한다.
행 순서는 바뀌어도 되지만, 중복·누락·모르는 `row_id` 나 `shop`·`source_product_id`
가 어긋나는 행이 있으면 병합이 실패하고 원본은 그대로 남는다.

**이 표본은 이번에 규칙이 바뀐 상품만 모은 진단용이다.**
전체 분류 정확도가 아니다. A·B 규칙이 안전한지, C·D 의 review 판단이
옳은지만 본다. 전체 정확도 95% 관문은 규칙이 확정된 뒤 별도 표본으로 잰다.

## 카테고리 15종

`expected_category` 에는 **왼쪽 ID 를 그대로** 쓴다. 이 15개 밖의 값은 오류다.
`frozen` · `chilled` 는 옛 분류에 있었지만 **지금은 없다** — 보관 상태는 카테고리가 아니다.

| ID | 한국어 | English | 경계 |
|---|---|---|---|
| `noodles` | 라면·면 | Noodles | 봉지·컵라면, 국수·냉면·당면. 조리된 국물요리는 `ready-meals` |
| `rice-grains-flour` | 쌀·곡물·가루 | Rice, Grains & Flour | 생쌀·잡곡·부침가루. 즉석밥은 `ready-meals` |
| `sauces-seasonings` | 장·소스·양념·오일 | Sauces & Seasonings | 고추장·간장·식용유·설탕·소금·잼. 김이 일부 들어간 복합 후리가케·시즈닝 |
| `kimchi-sides` | 김치·반찬·절임 | Kimchi & Side Dishes | 김치·장아찌·젓갈·조림. 데워 먹는 한 끼는 `ready-meals` |
| `ready-meals` | 즉석·간편식·떡·만두 | Ready Meals | 국·탕·찌개·죽·전·만두·떡·즉석밥·도시락 |
| `snacks-bakery-desserts` | 과자·빵·디저트 | Snacks, Bakery & Desserts | 과자·사탕·초콜릿·빵·케이크·아이스크림·견과 |
| `beverages` | 음료·커피·차 | Beverages | 음료·주스·커피·차·생수. 마시는 우유는 `tofu-dairy-eggs` |
| `produce` | 채소·과일 | Produce | 신선·건조 채소와 과일, 나물. 절인 것은 `kimchi-sides` |
| `tofu-dairy-eggs` | 두부·유제품·계란 | Tofu, Dairy & Eggs | 두부·묵·우유·치즈·요구르트·계란 |
| `meat` | 육류 | Meat | 정육·햄·소시지·육포. 조리된 고기 요리는 `ready-meals` |
| `seafood-fishcake-dried` | 수산·어묵·건해산물 | Seafood, Fishcake & Dried | 생선·회·어묵·맛살·건어물·수산 통조림 |
| `seaweed` | 김·해조류 | Seaweed | 김·미역·다시마. 조미김·김자반·김가루처럼 김 자체가 상품이면 여기 |
| `household-kitchen` | 생활·주방 | Household & Kitchen | 그릇·조리도구·세제·위생용품·밥솥·포장재 |
| `beauty-personal-care` | 뷰티·퍼스널케어 | Beauty & Personal Care | 스킨케어·메이크업·샴푸·비누·치약 |
| `lifestyle-stationery` | K-pop·문구·패션잡화 | Lifestyle & Stationery | K-pop 굿즈·앨범·문구·양말·의류·가방·잡화 |

### 자주 갈리는 경계

각 줄은 왼쪽 상품이 오른쪽 카테고리로 **확정**이라는 뜻이다.

```
조미김·김자반    seaweed                   김 자체가 상품이다
어묵·맛살       seafood-fishcake-dried    수산 가공품이다
마시는 우유      tofu-dairy-eggs           유제품이 먼저다
즉석밥          ready-meals               데워서 바로 먹는다
냉동만두        ready-meals               보관 상태는 카테고리가 아니다
논할랄 라면      noodles                   할랄 여부는 카테고리가 아니다
```

**위 여섯 줄은 경계가 확정된 것이라 `ambiguous` 가 아니다.** 여기에도 표에도 없고
어느 한쪽으로 정할 근거도 없을 때만 `ambiguous` + `notes=taxonomy_overlap` 을 쓴다
(예: 과자·차·주방용품이 비슷한 비중으로 섞인 혼합 선물세트).

## verdict — 셋만 허용한다

`correct` · `incorrect` · `ambiguous` 외의 값은 **오류이며 집계가 중단된다.**
대소문자와 앞뒤 공백은 무시한다.

경계는 **"상품이 무엇인지 아는가"** 와 **"카테고리를 고를 수 있는가"** 두 축으로 갈린다.

| verdict | 상품 파악 | 카테고리 | 필수 입력 |
|---|---|---|---|
| `incorrect` | 된다 | 맞는 것 **하나가 명확**한데 도구가 틀렸다 | `expected_category` |
| `ambiguous` | 된다 | 둘 이상이 **동등하게 타당**하거나 15종에 **맞는 게 없다** | `notes` |
| `correct` | — | 도구 판정이 맞다. 또는 **URL 까지 봐도 정보가 부족해** 책임 있게 분류할 수 없어서 review 가 옳다 | — |

`ambiguous` 의 `notes` 는 둘 중 하나여야 한다.
**아래 표에서 경계가 이미 정해진 상품은 `ambiguous` 가 아니다.**

```
taxonomy_overlap   두 카테고리가 동등하게 타당하다
                   (예: 과자·차·주방용품이 비슷한 비중으로 섞인 혼합 선물세트)
taxonomy_gap       15종에 맞는 항목이 없다          (예: 반려동물 용품, 건강기능식품)
```

**`correct` 와 `ambiguous` 를 가르는 것은 상품 정보의 유무다.**

```
상품이 뭔지 모르겠다 (이름이 불충분하고 URL 도 도움이 안 된다)   → correct   분류 불가가 맞다
상품은 확실히 아는데 카테고리가 안 정해진다                    → ambiguous  체계의 문제다
```

## 판정이 비어 있는 행 (`primary_category` 없음)

`C_reclassified_noisy` · `D_narrowed_to_review` 는 review 로 남은 상품이다.
**"review 로 두는 것이 옳았는가" 를 채점한다.** 위 표를 그대로 적용하면 된다.

```
상품을 보니 카테고리 하나가 명확하다        → incorrect + expected_category
상품은 알겠는데 둘이 동등하다               → ambiguous + notes
URL 까지 봐도 상품 정보가 부족하다          → correct   (review 가 옳다)
```

**확신이 없으면 반드시 `url` 을 열어 실제 상품을 본다.** 이름만 보고 넘겨짚어
`correct` 를 주면 이 평가 자체가 무의미해진다. 열어봐도 모르겠으면 `correct`
(분류 불가가 맞다) 이지 추측이 아니다.

## 집단별로 묻는 것이 다르다

| group | 확인할 것 |
|---|---|
| `A_parent_child_resolved` | 하위 라벨을 택한 것이 맞나. `old_category` 는 충돌이었다 |
| `B_name_resolved_broad` | 상품명으로 좁힌 결과가 맞나. 이름이 오해를 부르지 않았나 |
| `C_reclassified_noisy` | review 로 남긴 것이 맞나 |
| `D_narrowed_to_review` | 규칙을 좁혀 판정을 **잃은** 상품이다. 잃은 게 옳았나 |

`D` 에서 `old_category` 가 맞았다면 `incorrect` 다 — 규칙을 과하게 좁힌 것이다.

## 애매할 때의 기준

- **보관 상태는 카테고리가 아니다.** 냉동만두는 `frozen` 이 아니라 `ready-meals` 다.
- **논할랄도 카테고리가 아니다.** 논할랄 라면은 `noodles` 다.
- **용도 기준으로 본다.** 김 조미료는 `sauces-seasonings`, 반찬김은 `seaweed`.
- **비식품은 성격으로 가른다.** 주방도구 `household-kitchen`,
  화장품 `beauty-personal-care`, K-pop·문구·양말 `lifestyle-stationery`.
- 15종 어디에도 안 맞으면 `ambiguous` + `notes=taxonomy_gap`.

## 입력 오류는 집계를 막는다

`--score` 는 아래를 만나면 **집계하지 않고 종료 코드 1** 로 끝난다.
결과를 먼저 보고 기준을 맞추는 일을 막기 위해서다.

```
허용되지 않는 verdict
incorrect 인데 expected_category 가 비어 있음
expected_category 가 config/category_rules.json 에 없는 ID
ambiguous 인데 notes 가 taxonomy_overlap · taxonomy_gap 이 아님
verdict 없이 expected_category 만 적힘
```

## 정확도 계산

```
주 지표   correct / (correct + incorrect)              ambiguous 제외
하한      correct / (correct + incorrect + ambiguous)  ambiguous 를 오답으로
```

둘 다 출력하고, 전체·집단별·카테고리별로 각각 낸다.
`ambiguous` 가 많으면 규칙이 아니라 **분류 체계 자체**를 손봐야 한다는 신호다.
