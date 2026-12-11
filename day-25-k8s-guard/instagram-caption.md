문법은 맞는데 파드가 0개.

YAML은 유효하다. 그런데 서비스는 503을 낸다. 이유는 문법이 아니라 배선이다.
· Service selector(app: web-app)와 파드 레이블(app: mochi-web)이 한 글자 다르면 Endpoints가 0개다.
· ConfigMap 이름은 맞는데 키가 log_level / LOG_LEVEL로 갈리면 파드가 ContainerCreating에서 멈춘다.
· maxUnavailable: 2에 replicas: 2면 업데이트 때 파드가 전부 내려간다. 무중단용 설정이 반대로 동작한다.
· PDB minAvailable: 2에 replicas: 1이면 드레인이 영원히 끝나지 않는다.

Day 25 · k8s-guard
쿠버네티스 매니페스트를 apply 하기 전에 "적용하면 무엇이 되는지" 재는 MCP를 만들었다.
문서 · 스키마 · 워크로드 · 배선 · 설정 · 저장 · 가용성 · 보안 · 순서 · 변경 열 층, 89개 규칙으로 보고
통과 / 주의 / 보류로 판정한다. 클러스터에는 붙지 않는다. kubeconfig도, 네트워크도 쓰지 않고 파일만 읽는다.

이런 것도 계산한다
· 롤링 업데이트가 한 번에 몇 개를 내리는지 (퍼센트는 API처럼 올림/내림)
· Service targetPort 이름이 어느 컨테이너 포트에도 없는지
· HPA가 CPU 사용률 기준인데 cpu requests가 없는지
· CRD보다 CR이 먼저 와서 첫 apply가 실패하는지
· selector를 바꾸면 API가 immutable로 거부한다는 것, PVC는 줄일 수 없다는 것

공개 매니페스트로 실측했다
· 12개 프로젝트 · 16파일 · 181문서 · 6.63MB (prometheus-operator 4.6MB bundle 포함)
· 파싱 181/181 · 실패 0 · 읽기+감사 4.3초 (파일당 평균 0.27초)
· 판정: 주의 12 · 보류 2 · 통과 2, 규칙 22종이 실제로 걸렸다
· kubernetes-validate와 같은 181문서 대조 → 어긋난 판정 0
  (처음엔 우리만 오류 4건이었는데, 전부 RBAC 이름의 ':'를 DNS 규칙으로 오해한 오탐이라 고쳤다)
· 막음 2건은 metrics-server 기본 매니페스트. Deployment와 Service에 selector가 없다.

변이 13종을 심었다
selector 비움 · template 레이블 어긋남 · targetPort 이름 없음 · ConfigMap 참조 없음 ·
probe 이름 포트 없음 · maxUnavailable 100% · replicas 1 + maxUnavailable 1 · 평문 비밀번호 ·
privileged · readinessProbe 제거 · 리소스 제거 · latest 태그 → 13/13 탐지, 놓친 변이 0.

예제 before → after
25/100 보류 → 100/100 통과
막음 10 → 0 · 주의 16 → 0 · 참고 14 → 0 · 걸린 것 40 → 0
고친 것: selector · targetPort · ConfigMap 키 · digest 고정 · probe 분리 · PDB 2/3 · HPA 3~10 ·
NetworkPolicy · CRD 먼저 · Namespace 먼저.

한계도 적어 뒀다
클러스터에 이미 있는 것(Namespace · CRD · StorageClass · 애드미션 웹훅)은 모른다. 그래서 "묶음에 없다"가
"클러스터에 없다"는 아니다. Helm/Kustomize는 렌더하지 않고 건너뛴다. 실제 스케줄 · 이미지 실행 · 헬스도 모른다.
아무것도 적용하거나 고치지 않는다.

규칙 89종 · MCP 툴 17개 · pytest 270.

github.com/where-is-the-error/daily-mcp-skills/tree/main/day-25-k8s-guard

#MCP #쿠버네티스 #Kubernetes #K8s #DevOps #YAML #매니페스트 #배포 #SRE #개발자 #1일1스킬 #파이썬
