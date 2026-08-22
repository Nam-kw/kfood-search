# 진단 표본 채점 기준 (1D)

결과를 보기 전에 고정한다. 채점 도중에 기준을 바꾸지 않는다.

```bash
python scripts/category_dry_run.py --diagnose out/diagnose   # 표본 생성
python scripts/category_dry_run.py --score out/diagnose/diagnose.csv   # 집계
```

## verdict — 셋만 허용한다

`correct` · `incorrect` · `ambiguous` 외의 값은 집계에서 빠지고 오류로 보고된다.
대소문자와 앞뒤 공백은 무시한다.

| verdict | 언제 |
|---|---|
| `correct` | `primary_category` 가 이 상품에 맞다 |
| `incorrect` | 다른 카테고리가 맞다. **`expected_category` 를 반드시 적는다** |
| `ambiguous` | 사람이 봐도 둘 이상이 똑같이 타당하다 |

## 판정이 비어 있는 행 (`primary_category` 없음)

`C_reclassified_noisy` · `D_narrowed_to_review` 는 review 로 남은 상품이다.
**"review 로 두는 것이 옳았는가" 를 채점한다.**

```
사람이 보고 카테고리를 명확히 고를 수 있다   → incorrect + expected_category
사람이 봐도 정말 판단이 갈린다              → ambiguous
review 가 맞다 (신호가 모순되거나 부족하다)   → correct
```

상품명만으로 확신할 수 없으면 `url` 을 열어 실제 상품을 본다.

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
- 15종 어디에도 안 맞으면 `ambiguous` 로 두고 `notes` 에 이유를 적는다.

## 정확도 계산

```
주 지표   correct / (correct + incorrect)              ambiguous 제외
하한      correct / (correct + incorrect + ambiguous)  ambiguous 를 오답으로
```

둘 다 출력하고, 전체·집단별·카테고리별로 각각 낸다.
`ambiguous` 가 많으면 규칙이 아니라 **분류 체계 자체**를 손봐야 한다는 신호다.
