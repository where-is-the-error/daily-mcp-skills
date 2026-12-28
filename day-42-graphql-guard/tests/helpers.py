"""Small helpers shared by the tests."""

from __future__ import annotations

from pathlib import Path

from graphql_guard.audit import audit_bundle
from graphql_guard.bundle import Bundle, OperationFile

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"


def bundle(schema: str | None = None, ops: dict[str, str] | None = None,
           baseline: str | None = None, policy: str | None = None) -> Bundle:
    b = Bundle(schema_text=schema)
    for name, text in (ops or {}).items():
        b.operations.append(OperationFile(name=name, text=text))
    if baseline is not None:
        b.baseline_text = baseline
    if policy is not None:
        b.policy_text = policy
        b.has_policy_file = True
    return b


def audit(schema: str | None = None, ops: dict[str, str] | None = None,
          baseline: str | None = None, policy: str | None = None):
    return audit_bundle(bundle(schema=schema, ops=ops, baseline=baseline, policy=policy))


def rules_of(schema: str | None = None, ops: dict[str, str] | None = None,
             baseline: str | None = None, policy: str | None = None) -> set[str]:
    return set(audit(schema=schema, ops=ops, baseline=baseline, policy=policy).by_rule)


# A small clean schema used by operation tests.
CLEAN_SDL = '''
"""사용자."""
type User implements Node {
  """ID."""
  id: ID!
  """이름."""
  name: String!
  """소개."""
  bio: String @deprecated(reason: "Use profile instead.")
  """글 목록."""
  posts("""개수.""" first: Int = 10, """커서.""" after: String): PostConnection!
}

"""글."""
type Post implements Node {
  """ID."""
  id: ID!
  """제목."""
  title: String!
  """상태."""
  status: Status!
  """태그."""
  tags("""개수.""" limit: Int = 10): [String!]!
}

"""노드."""
interface Node {
  """ID."""
  id: ID!
}

"""상태."""
enum Status {
  """초안."""
  DRAFT
  """게시."""
  PUBLISHED
  """옛 값."""
  OLD @deprecated(reason: "Use PUBLISHED.")
}

"""검색 결과."""
union SearchResult = User | Post

"""페이지."""
type PageInfo {
  """다음."""
  hasNextPage: Boolean!
  """이전."""
  hasPreviousPage: Boolean!
  """시작."""
  startCursor: String
  """끝."""
  endCursor: String
}

"""글 연결."""
type PostConnection {
  """가장자리."""
  edges: [PostEdge!]!
  """페이지."""
  pageInfo: PageInfo!
}

"""글 가장자리."""
type PostEdge {
  """노드."""
  node: Post!
  """커서."""
  cursor: String!
}

"""글 입력."""
input PostInput {
  """제목."""
  title: String!
  """본문."""
  body: String
  """상태."""
  status: Status = DRAFT
}

"""조건."""
input Filter {
  """상태."""
  status: Status
  """태그."""
  tag: String
}

'''


CLEAN_QUERY_SDL = CLEAN_SDL + '''
"""읽기."""
type Query {
  """나."""
  me: User!
  """사용자 하나."""
  user("""ID.""" id: ID!, """옛 인자.""" legacy: Boolean @deprecated(reason: "Use filter.")): User
  """사용자 목록."""
  users("""개수.""" first: Int = 10, """커서.""" after: String, """조건.""" filter: Filter): [User!]!
  """글 하나."""
  post("""ID.""" id: ID!): Post
  """검색."""
  search("""검색어.""" query: String!): SearchResult
  """수."""
  count: Int!
  """글 쓰기."""
  createPost("""입력.""" input: PostInput!): Post!
}

"""쓰기."""
type Mutation {
  """글 쓰기."""
  createPost("""입력.""" input: PostInput!): Post!
}
'''
