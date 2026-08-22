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

```
taxonomy_overlap   두 카테고리가 동등하게 타당하다   (예: 우유 → beverages / tofu-dairy-eggs)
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
