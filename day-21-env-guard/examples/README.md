# examples

`before/` 는 실제 저장소에서 흔한 '로컬에선 되는데 배포에서 죽는' 모양을 모아 둔 **합성 예제**입니다.
`after/` 는 같은 앱을 규칙에 맞게 고친 것입니다. 실제 회사 코드가 아닙니다.

```bash
env-guard check examples/before --store examples/store.json --env production
env-guard check examples/after  --store examples/store.json --env production
env-guard compare examples/before examples/after --store examples/store.json --env production
```
