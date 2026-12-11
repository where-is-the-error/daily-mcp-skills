# k8s-guard

**문법은 맞는데 파드가 0개.** 쿠버네티스 매니페스트를 `kubectl apply` 하기 전에,
문법이 아니라 **적용한 뒤에 무엇이 되는지**를 재는 MCP 서버입니다.

- YAML 은 유효한데 **Service selector 가 파드 레이블과 안 맞으면** Endpoints 가 0개다. 뜬 것처럼 보이지만 503 이다.
- `maxUnavailable: 2`, `replicas: 2` 면 업데이트 때 **파드가 전부 내려간다**. 무중단용 설정이 반대로 동작한다.
- `PDB minAvailable: 2` 에 `replicas: 1` 이면 **드레인이 영원히 끝나지 않는다**.
- `extensions/v1beta1` 은 1.16 에서 사라졌다 — API 서버가 요청을 거부한다.
- `ConfigMap` 이름은 맞는데 **키가 다르면** 파드는 `ContainerCreating` 에서 멈춘다.

`k8s-guard` 는 이걸 **문서·스키마·워크로드·배선·설정·저장·가용성·보안·순서·변경** 열 영역으로
나눠 재고, `통과 / 주의 / 보류` 로 판정합니다. **클러스터에 접속하지 않고 파일만 읽으며,
아무것도 적용·수정하지 않습니다.**

```text
점수 25/100 · 판정 보류 (막음 10 · 주의 16 · 참고 14)
  · 적용이 거부됨: 2건
  · 파드가 뜨지 않음: 5건
  · 트래픽이 끊김: 4건
  · 업데이트·드레인이 막힘: 3건
  · 설정·보안 노출: 14건
■ Service/mochi/web — 이 묶음의 워크로드 2개와 selector(app=web-app)가 하나도 안 맞음
■ Deployment/mochi/web — web: ConfigMap 'mochi-config' 에 키 'log_level' 없음(가진 키: LOG_LEVEL)
■ PodDisruptionBudget/mochi/web — minAvailable 2 ≥ Deployment/mochi/web replicas 1 — 드레인 불가
■ Deployment/mochi/worker — worker: cpu requests 1 > limits 500m
▲ Deployment/mochi/web — replicas 1 · maxUnavailable 1 — 업데이트 때 잠깐 끊김
```

## 원본 2개

| 원본 | 라이선스 | 별 · 최근 푸시 (확인 2026-12-11) | 가져온 설계 |
|---|---|---|---|
| [containers/kubernetes-mcp-server](https://github.com/containers/kubernetes-mcp-server) — Kubernetes·OpenShift MCP | **Apache-2.0** | ★2,315 · 2026-12-11 | **적용 전에 계획을 읽는다.** 클러스터를 바꾸는 일은 '무엇이 바뀌는지'를 먼저 보여 주고, 도구 셋을 작게 유지하며, 읽기와 쓰기를 나눈다. |
| [Flux159/mcp-server-kubernetes](https://github.com/Flux159/mcp-server-kubernetes) — kubectl MCP | **MIT** | ★1,619 · 2026-12-07 | **컨텍스트를 좁혀 읽는다.** namespace·리소스 단위로 좁혀 묻고, 파괴적 조작은 사람의 확인을 받는다. 응답은 사람이 읽을 표로 돌려준다. |

두 원본의 **코드를 복사하지 않았습니다.** 위의 두 태도(적용 전 계획·좁혀 읽기)만 가져와,
어느 쪽도 하지 않던 **정적 적용 게이트**를 새로 만들었습니다. 두 원본은 클러스터에 붙어
`kubectl` 을 실행합니다 — 이 도구는 **클러스터 주소도, kubeconfig 도, 네트워크도 쓰지 않고**
YAML 파일만 읽습니다. 그래서 CI·PR 리뷰·에디터 안에서도 같은 판정이 나옵니다.

## 무엇을 재나

| 층 | 보는 것 | 예 |
|---|---|---|
| 문서 | YAML 파싱·중복 키·템플릿·List·다중 문서 | 같은 문서에 `replicas` 가 두 번(뒤 값이 이김) |
| 스키마 | 필수 필드·제거된 API·이름 규칙·selector 불일치·중복 객체 | `extensions/v1beta1` Deployment, selector ≠ template labels |
| 워크로드 | 이미지 태그·requests/limits·probe·롤링 업데이트 계산 | `maxUnavailable 25%` × replicas 10 → 한 번에 2개 |
| 배선 | Service selector·targetPort·포트 중복, Ingress backend, NetworkPolicy | selector 가 맞는 워크로드 0개 → Endpoints 0 |
| 설정·비밀 | ConfigMap/Secret 참조와 키, envFrom, 볼륨 items, env 이름·중복·평문 비밀 | `configuration` 키만 있고 `config` 키가 없음 |
| 저장 | PVC 크기·accessModes·StorageClass, RWO 공유, StatefulSet serviceName | RWO PVC 를 replicas 3 이 마운트 |
| 가용성 | HPA 대상·min/max·CPU requests, PDB minAvailable·maxUnavailable | PDB minAvailable == replicas → 드레인 불가 |
| 보안 | privileged·root·hostNetwork/hostPID·capabilities·readOnlyRootFS·seccomp | `privileged: true`, `allowPrivilegeEscalation` 미설정 |
| 적용 순서 | CRD↔CR, Namespace↔리소스, 권장 순서 | CR 이 CRD 보다 위에 있어 첫 apply 실패 |
| 변경 | selector 불변·PVC 축소·replicas 감소·포트 이름·ConfigMap 키 삭제 | selector 변경은 API 가 거부, PVC 는 줄일 수 없음 |

## 설치

```bash
cd day-25-k8s-guard
pip install -e ".[dev]"          # mcp, PyYAML, pytest
pip install -e ".[measure]"      # 실측 재현: kubernetes-validate
```

## CLI

```bash
k8s-guard check examples/before                # 25/100 · 보류 (exit 2)
k8s-guard check examples/after                 # 100/100 · 통과 (exit 0)
k8s-guard find examples/before --severity block
k8s-guard network examples/before              # Service selector → 워크로드 0개
k8s-guard order examples/before                # CRD·Namespace 순서 문제
k8s-guard compare examples/before examples/after
k8s-guard rules --area 배선
```

종료 코드는 `0 통과 · 1 주의 · 2 보류 · 3 오류` — CI 에서 그대로 게이트로 쓸 수 있습니다.

## MCP 툴 17개

`open_bundle` · `release_gate` · `list_resources` · `find_problems` · `inspect_resource` ·
`workload_report` · `placement_report` · `network_report` · `config_report` · `storage_report` ·
`availability_report` · `security_report` · `apply_order` · `compare_bundles` ·
`rule_catalog` · `explain_rule` · `overview`

```json
{"mcpServers": {"k8s-guard": {
  "command": "python", "args": ["-m", "k8s_guard.server"],
  "env": {"K8S_GUARD_DIR": "/path/to/manifests"}}}}
```

`K8S_GUARD_DIR` 를 주면 경로가 그 폴더 밖으로 나가지 않습니다. 도구는 전부 읽기 전용입니다.

## 규칙 89종

| 영역 | 막음 | 주의 | 참고 | 합 |
|---|---:|---:|---:|---:|
| 문서 | 3 | 1 | 2 | 6 |
| 스키마 | 11 | 3 | 0 | 14 |
| 워크로드 | 4 | 7 | 3 | 14 |
| 배선 | 5 | 4 | 1 | 10 |
| 설정·비밀 | 5 | 6 | 1 | 12 |
| 저장 | 3 | 2 | 1 | 6 |
| 가용성 | 4 | 2 | 2 | 8 |
| 보안 | 1 | 4 | 3 | 8 |
| 적용 순서 | 0 | 1 | 1 | 2 |
| 변경 | 2 | 4 | 3 | 9 |
| **합** | **38** | **34** | **17** | **89** |

점수는 **고유 규칙 수**로 냅니다(같은 규칙이 리소스 20개에 걸려도 '고칠 곳'은 하나).
막음 1종 −6(최대 −45) · 주의 1종 −2(최대 −25) · 참고 1종 −0.5(최대 −10).
읽지 못한 파일이 하나라도 있으면 점수 상한은 30입니다.

## 실측 (2026-12-11)

### ① 공개 매니페스트 181문서

12개 프로젝트 · 16파일 · **181문서 · 6.63MB** — kubernetes/examples·website, ingress-nginx,
GoogleCloudPlatform microservices-demo, prometheus-operator bundle(4.6MB), argo-cd install(2.1MB),
metallb, local-path-provisioner, keda, nginxinc/kubernetes-ingress, metrics-server,
kube-state-metrics.

- 파싱 **181/181문서 · 실패 0** (PyYAML 이 모르는 `=` 태그를 만나 4.6MB bundle 이 통째로 실패하던 것을 잡아 고침)
- 읽기+감사 **4.3초** (6.63MB · 181문서 · 16파일) — 파일당 평균 0.27초, 4.6MB bundle 2.7초
- 판정: **주의 12 · 보류 2 · 통과 2** · 걸린 것 203건(막음 2 · 주의 78 · 참고 123) · 규칙 **22종**이 실제로 걸림
- 가장 많이 걸린 것: `progress-deadline-missing` 33 · `image-no-digest` 26 · `seccomp-missing` 21 ·
  `no-readiness-probe` 14 · `liveness-equals-readiness` 12 · `image-latest` 9
- 막음 2건은 둘 다 metrics-server 기본 매니페스트 — Deployment·Service 에 **selector 가 없음**
  (배포본은 kustomize/helm 이 채우지만, 이 파일만 apply 하면 거부·Endpoints 0)

### ② kubernetes-validate 와 대조

같은 181문서를 [kubernetes-validate](https://pypi.org/project/kubernetes-validate/)(JSON Schema)로
독립 검증해 스키마 판정을 맞춰 봤습니다.

| | 문서 |
|---|---:|
| 검사 | 181 |
| 둘 다 오류 | 1 (`Deployment/kube-system/metrics-server` — `'selector' is a required property`) |
| validate 만 오류 | **0** |
| 우리만 오류 | **0** |
| 둘 다 깨끗 | 180 |

처음에는 우리만 오류 4건이었고, 전부 metallb 의 `ClusterRole/metallb-system:controller` 였습니다 —
**RBAC 이름은 DNS 가 아니라 path segment 라 ':' 를 쓸 수 있다**는 걸 놓친 오탐이었고, 고친 뒤 0이 됐습니다.

### ③ 변이 13종

온라인 부티크(35문서, 기준 92점)에 결함을 하나씩 심고, 그 결함을 규칙이 잡는지 셌습니다.

| 심은 결함 | 잡은 규칙 |
|---|---|
| readinessProbe 제거 | `no-readiness-probe` |
| 이미지 latest | `image-latest` |
| resources 제거 | `no-resources` |
| maxUnavailable 100% | `max-unavailable-all` |
| selector 비움 | `selector-empty` |
| template 레이블 어긋남 | `selector-template-mismatch` |
| replicas 1 · maxUnavailable 1 | `single-replica-update` |
| env 에 비밀번호 그대로 | `literal-secret` |
| probe 이름 포트 없음 | `probe-port-missing` |
| privileged | `privileged` |
| ConfigMap 참조 없음 | `configmap-ref-missing` |
| Service selector 어긋남 | `service-selector-matches-nothing` |
| targetPort 이름 없음 | `service-target-port-mismatch` |

**13/13 탐지 · 놓친 변이 0.** (점수는 92 → 52~86으로 떨어집니다.)

### ④ 예제 before → after

`examples/before` — mochi 앱 13문서: selector 불일치 · targetPort 이름 없음 · ConfigMap 키 대소문자 ·
envFrom 이 없는 ConfigMap · 평문 비밀번호 · privileged · hostNetwork · requests>limits ·
maxUnavailable 1 / replicas 1 · PDB minAvailable 2 / replicas 1 · HPA min 3 > max 2 ·
ImagePull 이 latest · CR 이 CRD 보다 앞 · Namespace 가 맨 뒤.

**25/100 · 보류 (막음 10 · 주의 16 · 참고 14 · 걸린 것 40)**
→ `examples/after` **100/100 · 통과 (0건)**. digest 고정 · requests=limits(Guaranteed) ·
probe 분리 · 보안 컨텍스트 5종 · ClusterIP+Ingress · TLS secret 동봉 · PDB 2/3 ·
HPA 3~10 · NetworkPolicy 2장 · CRD 먼저 · Namespace 먼저.

`compare` 는 before→after 에서 **`service-selector-changed`(warn)** 와
`image-changed` · `replicas-reduced` 를 따로 표시합니다 — 고치는 과정에서 실제로 바뀐 위험입니다.

## 안전

- **읽기 전용.** apply·patch·delete·exec 없음. kubeconfig·클러스터 주소·네트워크를 쓰지 않는다.
- 경로는 `K8S_GUARD_DIR` 안으로 제한. 원본 파일을 고치지 않는다.
- 보고서에 **비밀 값**을 쓰지 않는다(이름만). `literal-secret` 은 값이 아니라 '값이 그대로 있다'만 말한다.
- 모르는 것은 통과로 바꾸지 않는다. `templated-file`·`unknown-kind` 로 남기고 판정에서 빼되, 그 사실을 결과에 적는다.

## 한계

- **클러스터에 이미 있는 것**은 모른다: Namespace·CRD·StorageClass·기본값·애드미션 웹훅·오퍼레이터가
  만드는 객체. 그래서 '묶음에 없다'는 **'클러스터에 없다'가 아니다**(참조 누락은 warn).
- **Helm/Kustomize 를 렌더하지 않는다.** `{{ }}` 가 있으면 건너뛰고 그 사실을 적는다.
- 실제 **스케줄·이미지 실행·헬스·성능·비용**은 판정하지 않는다. probe 가 맞는 경로인지도 모른다.
- 서비스 메시·CNI 가 실제로 정책을 강제하는지, `kubectl apply` 의 3-way merge 결과는 모른다.
- CRD 안쪽(CR 스키마)은 검사하지 않는다. `unknown-kind` 로 남긴다.
- 롤링 업데이트는 **API 계산식**대로 센다. 실제로 얼마나 걸리는지는 모른다(모델).

## 파일

```text
k8s_guard/
  loader.py  model.py   loader.py    rules.py     audit.py     report.py    cli.py    server.py
examples/  before/ (13문서)   after/ (16문서)
tests/     270 tests (규칙 89종 전부 + compare 9종 + MCP stdio)
tools/     measure.py (코퍼스·대조·변이)
reels/     build_reels.py · build_audio.py · verify.py
```

```bash
python -m pytest           # 270 passed
python tools/measure.py    # 내려받아 실측 (파일은 저장소에 넣지 않음)
python reels/build_reels.py && python reels/verify.py
```
