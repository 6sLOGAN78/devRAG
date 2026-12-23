"""Support for the registry-driven cross-tenant matrix (plan 02-25, TEN-01, TEN-02, success criterion 5).

The rows come from the endpoints registry in ``conf/routes.yaml`` (every row with ``scope: tenant`` and
``implemented: true``); no endpoint list is written down in a test. Every such row must be covered by exactly one of

* ``BUILDERS``: the row has path parameters (a tenant id, a user id, a token). A builder creates tenant A's resource
  through the real API and returns a :class:`Target` that can replay the call with any ids.
* ``NO_ID_CHECKS``: the row has no path parameter (the tenant comes from the credential), so there is no id to swap.
  The entry is a list-isolation check.

A row in neither dict fails the matrix (see ``coverage_problems``). A later phase that adds a scope-tenant endpoint
must therefore extend this file in the same change.
"""
from __future__ import annotations

import hashlib
import json
import re
import secrets
import uuid
from collections.abc import Callable, Collection, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import yaml

from test.helpers.accounts import Account, AccountRegistry
from test.helpers.fake_provider import FakeProvider
from test.helpers.ingest import seed_parse_artifacts, text_pdf
from test.helpers.uploads import sql, tenant_object_keys, text_bytes
from test.testcases._routes import ROUTES_FILE  # conf/routes.yaml

_PLACEHOLDER = re.compile(r"\{(\w+)\}")
TOKENS = "/api/v1/system/tokens"
PROVIDERS = "/api/v1/providers"
MODELS = "/api/v1/models"
MODELS_DEFAULT = "/api/v1/models/default"
PARSER_BACKENDS = "/api/v1/parser-backends"
DATASETS = "/api/v1/datasets"
UPLOAD = "/api/v1/documents/upload"
CHATS = "/api/v1/chats"
PROVIDER_SLUG = "openai-compatible"
COMPAT = "OpenAI-API-Compatible"
NOT_FOUND = (404, 404, "not found")
CREDENTIAL_KEYS = ("last4", "base_url", "api_version")
# Made-up provider keys, built from parts. Tenant A's key must never appear in any answer to anyone.
A_PROVIDER_KEY = "-".join(("matrix", "a", "provider", "key", "0001"))
B_PROVIDER_KEY = "-".join(("matrix", "b", "provider", "key", "0002"))
# Model names that belong to A's side only (B's own calls use different names, so a name in B's answer is a leak).
A_CHAT_MODEL = "matrix-a-chat-" + uuid.uuid4().hex[:8]
A_EMBED_MODEL = "matrix-a-embed-" + uuid.uuid4().hex[:8]
# Dataset names that belong to A's side only.
A_TEAM_DATASET = "matrix-a-team-" + uuid.uuid4().hex[:8]
A_PRIVATE_DATASET = "matrix-a-private-" + uuid.uuid4().hex[:8]
A_TEAM_CHAT = "matrix-a-team-chat-" + uuid.uuid4().hex[:8]
A_PRIVATE_CHAT = "matrix-a-private-chat-" + uuid.uuid4().hex[:8]
# A private dataset that a normal member of A's workspace created in A's workspace (plan 03-19): its creator is not the owner.
A_NORMAL_PRIVATE_DATASET = "matrix-a-member-private-" + uuid.uuid4().hex[:8]


@dataclass(frozen=True)
class Row:
    """One registry row with ``scope: tenant`` that is implemented."""

    method: str
    path: str
    auth: str
    roles: tuple[str, ...]

    @property
    def key(self) -> str:
        return f"{self.method} {self.path}"

    @property
    def params(self) -> tuple[str, ...]:
        return tuple(_PLACEHOLDER.findall(self.path))


def load_tenant_rows(path: Path = ROUTES_FILE) -> list[Row]:
    """Rows with scope tenant and implemented true, read from the registry file."""
    data: dict[str, Any] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [
        Row(str(e["method"]).upper(), str(e["path"]), str(e.get("auth", "none")), tuple(e.get("roles") or ()))
        for e in data["endpoints"]
        if e.get("scope") == "tenant" and e.get("implemented") is True
    ]


# --- request plumbing -------------------------------------------------------------------------------------------


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def triple(resp: httpx.Response) -> tuple[int, Any, Any]:
    """(HTTP status, envelope code, envelope message): the tuple the matrix compares byte for byte."""
    try:
        body = resp.json()
    except ValueError:
        return resp.status_code, None, resp.text[:120]
    if not isinstance(body, dict):
        return resp.status_code, None, str(body)[:120]
    return resp.status_code, body.get("code"), body.get("message")


def random_value(name: str) -> list[str]:
    """Nonexistent ids for a placeholder: always a random 32-hex id, and for a token also a well-formed random token."""
    values = [uuid.uuid4().hex]
    if name == "token":
        values.append("ragflow-" + secrets.token_urlsafe(48)[:43])
    return values


def call(
    client: httpx.Client,
    method: str,
    template: str,
    token: str,
    ids: Mapping[str, str],
    *,
    body: Mapping[str, Any] | None = None,
    query: Mapping[str, str] | None = None,
    extra_body: Mapping[str, Any] | None = None,
) -> httpx.Response:
    """Send one request. ``extra_body`` is smuggled in underneath the route's own fields (ids in other positions)."""
    path = template.format(**ids)
    merged = {**(extra_body or {}), **(body or {})}
    # A fresh cookie jar per request: only the bearer under test authenticates, never a leftover session cookie.
    client.cookies.clear()
    return client.request(method, path, headers=bearer(token), params=dict(query) if query else None, json=merged if merged else None)


# --- the two-tenant world ---------------------------------------------------------------------------------------


@dataclass
class World:
    """Tenant A with a populated workspace, plus every kind of outsider that must not reach it."""

    client: httpx.Client
    a: Account  # owner of the workspace under test
    b: Account  # an unrelated tenant (the attacker)
    pending: Account  # B2: has only a pending invitation to A
    admin: Account  # member of A, role admin
    normal: Account  # member of A, role normal
    victim: Account  # member of A, role normal; the target of removal and role changes
    spare: Account  # registered, not in A; the target of an invitation
    a_tokens: list[dict[str, Any]] = field(default_factory=list)
    b_api_token: str = ""
    fake: FakeProvider | None = None  # the stack-mode fake provider A's provider points at
    provider_url: str = ""
    registry: AccountRegistry | None = None  # the registry that owns (and cleans up) every account of this world
    a_team_dataset: dict[str, Any] = field(default_factory=dict)  # A's dataset with permission team
    a_private_dataset: dict[str, Any] = field(default_factory=dict)  # A's dataset with permission me
    a_team_documents: list[dict[str, Any]] = field(default_factory=list)  # two documents A uploaded into the team dataset (plan 03-17)
    a_private_documents: list[dict[str, Any]] = field(default_factory=list)  # one document A uploaded into the private dataset
    a_text_document: dict[str, Any] = field(default_factory=dict)  # a .txt file in the team dataset for the text preview (plan 04-20)
    a_parsed_chunks: list[str] = field(default_factory=list)  # ids of the chunks seeded into the second team document (plan 04-18)
    a_log_id: str = ""  # a parsing-log entry seeded for the second team document (plan 04-19)
    a_task_id: str = ""  # a finished task seeded for the same document (plan 04-19)
    a_normal_private_dataset: dict[str, Any] = field(default_factory=dict)  # a `me` dataset the normal member created in A's workspace (plan 03-19)
    a_team_chat: dict[str, Any] = field(default_factory=dict)  # A's assistant shared with the team, bound to the team dataset (plan 05-08)
    a_private_chat: dict[str, Any] = field(default_factory=dict)  # A's assistant with permission me (plan 05-08)
    a_team_session: dict[str, Any] = field(default_factory=dict)  # A's own session on the team assistant (plan 05-09)
    a_team_message_id: str = ""
    a_image_id: str = ""
    scratch: dict[str, Any] = field(default_factory=dict)  # per-call disposable resources of the isolation table (plan 03-19)

    # reads performed as A -----------------------------------------------------------------------------------------
    def list_tokens(self, who: Account) -> list[dict[str, Any]]:
        resp = call(self.client, "GET", TOKENS, who.token, {}, query={"page_size": "100"})
        assert resp.status_code == 200, resp.text
        return list(resp.json()["data"])

    def members(self) -> list[dict[str, Any]]:
        resp = call(self.client, "GET", "/api/v1/tenants/{tenant_id}/users", self.a.token, {"tenant_id": self.a.tenant_id}, query={"page_size": "100"})
        assert resp.status_code == 200, resp.text
        return sorted(resp.json()["data"], key=lambda m: m["id"])

    def list_providers(self, who: Account, **query: str) -> httpx.Response:
        return call(self.client, "GET", PROVIDERS, who.token, {}, query=query or None)

    def snapshot_providers(self) -> Any:
        """A's provider list as the owner sees it (address, last4, models, dimensions, usage counters)."""
        resp = self.list_providers(self.a)
        assert resp.status_code == 200, resp.text
        return resp.json()["data"]

    def snapshot_models(self) -> Any:
        """A's configured models as the owner sees them (composite ids, dimensions, usage counters)."""
        resp = call(self.client, "GET", MODELS, self.a.token, {})
        assert resp.status_code == 200, resp.text
        return resp.json()["data"]

    def snapshot_defaults(self) -> Any:
        resp = call(self.client, "GET", MODELS_DEFAULT, self.a.token, {})
        assert resp.status_code == 200, resp.text
        return resp.json()["data"]

    def snapshot_datasets(self) -> Any:
        """A's datasets as their creator, the owner, sees them (both of A's own, with counters and times)."""
        resp = call(self.client, "GET", DATASETS, self.a.token, {}, query={"page_size": "100"})
        assert resp.status_code == 200, resp.text
        return resp.json()["data"]

    def snapshot_chats(self) -> Any:
        """A's assistants and their session rows; a refused session write must leave both unchanged."""
        resp = call(self.client, "GET", CHATS, self.a.token, {}, query={"page_size": "100"})
        assert resp.status_code == 200, resp.text
        return [
            (
                c["id"], c["name"], c["permission"], tuple(c["kb_ids"]), c["llm_id"], c["top_n"], c["similarity_threshold"], c["update_time"],
                tuple((sid, uid, hashlib.sha256(str(msg).encode()).hexdigest()) for sid, uid, msg in sql(
                    "SELECT `id`, `user_id`, `message` FROM `conversation` WHERE `dialog_id` = %s ORDER BY `id`", (c["id"],)
                )),
            )
            for c in resp.json()["data"]["items"]
        ]

    def snapshot_objects(self) -> list[str]:
        """Every object A's workspace holds in MinIO (by exact tenant prefix): an upload that crosses the boundary would add one."""
        return tenant_object_keys(self.a.tenant_id)

    def snapshot_documents(self) -> Any:
        """A's documents as the owner sees them, per dataset (names, sizes, counters, times): a delete that crosses the boundary would change them."""
        out: dict[str, Any] = {}
        for dataset in (self.a_team_dataset, self.a_private_dataset):
            if not dataset:
                continue
            resp = call(self.client, "GET", DATASETS + "/{dataset_id}/documents", self.a.token, {"dataset_id": str(dataset["id"])}, query={"page_size": "100"})
            assert resp.status_code == 200, resp.text
            out[str(dataset["id"])] = resp.json()["data"]
        return out

    @property
    def a_parsed_document(self) -> dict[str, Any]:
        """The second team document: its chunks were written host-side through the real doc store (``seed_chunks``), so no provider call builds the world."""
        return self.a_team_documents[1]

    def snapshot_chunks(self) -> Any:
        """The seeded document's chunks as the owner lists them (ids, texts, switches, origins): a refused chunk call that crosses a boundary would change them."""
        if not self.a_parsed_chunks:
            return []
        path = DATASETS + "/{dataset_id}/documents/{doc_id}/chunks"
        ids = {"dataset_id": str(self.a_team_dataset["id"]), "doc_id": str(self.a_parsed_document["id"])}
        resp = call(self.client, "GET", path, self.a.token, ids, query={"size": "100"})
        assert resp.status_code == 200, resp.text
        return [(c["id"], c["text"], c["enabled"], c["origin"]) for c in resp.json()["data"]["items"]]

    def snapshot_ingestion(self) -> Any:
        """A's ingestion summary, the seeded log entry and the seeded task as the owner reads them: a refused read or check must change none of it."""
        if not self.a_log_id:
            return []
        dataset_id = str(self.a_team_dataset["id"])
        out = []
        for path, ids in (
            (DATASETS + "/{dataset_id}/ingestions/summary", {"dataset_id": dataset_id}),
            (DATASETS + "/{dataset_id}/ingestions/{log_id}", {"dataset_id": dataset_id, "log_id": self.a_log_id}),
            ("/v1/task/status/{task_id}", {"task_id": self.a_task_id}),
        ):
            resp = call(self.client, "GET", path, self.a.token, ids)
            assert resp.status_code == 200, resp.text
            out.append(resp.json()["data"])
        return out

    def snapshot_tokens(self) -> Any:
        return sorted(self.list_tokens(self.a), key=lambda t: t["token"])

    def snapshot_members(self) -> Any:
        return self.members()

    def snapshot(self) -> dict[str, Any]:
        """Everything of A's that a cross-tenant call could touch, read as A and as the invited and joined users."""
        roles: dict[str, Any] = {}
        for name in ("pending", "admin", "normal", "victim"):
            who: Account = getattr(self, name)
            resp = call(self.client, "GET", "/v1/tenant/list", who.token, {})
            assert resp.status_code == 200, resp.text
            roles[name] = sorted((m["tenant_id"], m["role"]) for m in resp.json()["data"])
        return {
            "members": self.members(),
            "tokens": self.snapshot_tokens(),
            "memberships": roles,
            "providers": self.snapshot_providers(),
            "models": self.snapshot_models(),
            "defaults": self.snapshot_defaults(),
            "datasets": self.snapshot_datasets(),
            "chats": self.snapshot_chats(),
            "objects": self.snapshot_objects(),
            "documents": self.snapshot_documents(),
            "assets": self.snapshot_assets(),
            "chunks": self.snapshot_chunks(),
            "ingestion": self.snapshot_ingestion(),
        }

    def snapshot_assets(self) -> Any:
        from test.helpers.uploads import sql

        return sql("SELECT `id`, `doc_id`, `generation_id`, `sha256`, `object_key` FROM `document_asset` WHERE `tenant_id`=%s ORDER BY `id`", (self.a.tenant_id,))

    def a_identifiers(self) -> list[str]:
        """Values that belong to A's side only; none may ever appear in a response to B."""
        out = [self.a.tenant_id, self.a.user_id, self.a.email, self.a.nickname]
        if self.a_image_id:
            out.append(self.a_image_id)
        for acc in (self.admin, self.normal, self.victim, self.pending):
            out += [acc.user_id, acc.email, acc.nickname]
        for tok in self.a_tokens:
            out += [str(tok["token"]), str(tok["beta"])]
        if self.fake is not None:
            out += [A_PROVIDER_KEY, A_CHAT_MODEL, A_EMBED_MODEL]
        for dataset in (self.a_team_dataset, self.a_private_dataset, self.a_normal_private_dataset):
            out += [str(dataset.get("id", "")), str(dataset.get("name", ""))]
        for doc in (*self.a_team_documents, *self.a_private_documents):
            out += [str(doc.get("id", "")), str(doc.get("name", ""))]
        for chat in (self.a_team_chat, self.a_private_chat):
            out += [str(chat.get("id", "")), str(chat.get("name", ""))]
        out += [str(self.a_team_session.get("id", "")), self.a_team_message_id]
        out += [str(self.a_text_document.get("id", "")), str(self.a_text_document.get("name", ""))]
        out += self.a_parsed_chunks
        out += [self.a_log_id, self.a_task_id]
        return [v for v in out if v]


def a_embed_id() -> str:
    """The composite id of A's embedding model."""
    return f"{A_EMBED_MODEL}@{COMPAT}"


def a_chat_id() -> str:
    """The composite id of A's chat model."""
    return f"{A_CHAT_MODEL}@{COMPAT}"


def _ok(resp: httpx.Response, what: str) -> dict[str, Any]:
    assert resp.status_code == 200 and resp.json().get("code") == 0, f"{what} failed: HTTP {resp.status_code}"
    return resp.json()


def resource_of(row: Row) -> str:
    """Which part of ``World.snapshot()`` a row's resource lives in."""
    if "/tokens" in row.path:
        return "tokens"
    if row.path.startswith(PROVIDERS):
        return "providers"
    if row.path.startswith(MODELS):
        return "models"
    if row.path.startswith("/v1/task/status") or (row.path.startswith(DATASETS + "/") and ("/ingestions" in row.path or "/embedding/check" in row.path)):
        return "ingestion"
    if row.path.startswith(DATASETS + "/") and "/chunks" in row.path:
        return "chunks"
    if row.path == DATASETS + "/search":
        return "chunks"  # a retrieval test reads chunks; a refused one must leave them as they were
    if row.path.startswith(DATASETS + "/") and ("/pages/" in row.path or row.path.endswith("/content")):
        return "documents"
    if row.path.startswith(DATASETS + "/") and "/documents" in row.path:
        return "documents"
    if row.path.startswith(DATASETS):
        return "datasets"
    if row.path.startswith(("/api/v1/documents/images/", "/api/v1/documents/artifact/")):
        return "assets"
    if row.path.startswith(UPLOAD):
        return "objects"
    if row.path.startswith((CHATS, "/api/v1/chat/")):
        return "chats"
    return "members"


def build_world(client: httpx.Client, registry: AccountRegistry, fake: FakeProvider | None = None) -> World:
    """Register the accounts through the real endpoints and build A's workspace through the real API.

    With ``fake`` (the stack-mode fake provider) A also gets a configured provider, saved through the real PUT.
    """
    a = registry.register(prefix="mxa")
    b = registry.register(prefix="mxb")
    pending = registry.register(prefix="mxp")
    admin = registry.register(prefix="mxm")
    normal = registry.register(prefix="mxn")
    victim = registry.register(prefix="mxv")
    spare = registry.register(prefix="mxs")
    world = World(client, a, b, pending, admin, normal, victim, spare, registry=registry)
    users = "/api/v1/tenants/{tenant_id}/users"
    ids = {"tenant_id": a.tenant_id}
    for member in (admin, normal, victim, pending):
        _ok(call(client, "POST", users, a.token, ids, body={"email": member.email}), "invite")
    for member in (admin, normal, victim):
        _ok(call(client, "PATCH", "/api/v1/tenants/{tenant_id}", member.token, ids, body={"action": "accept"}), "accept")
    _ok(call(client, "PATCH", users + "/{user_id}", a.token, {**ids, "user_id": admin.user_id}, body={"role": "admin"}), "promote")
    for _ in range(2):
        world.a_tokens.append(_ok(call(client, "POST", TOKENS, a.token, {}), "create token")["data"])
    world.b_api_token = str(_ok(call(client, "POST", TOKENS, b.token, {}), "create B token")["data"]["token"])
    if fake is not None:
        world.fake, world.provider_url = fake, fake.stack_base_url
        body = {
            "provider": COMPAT,
            "base_url": fake.stack_base_url,
            "api_key": A_PROVIDER_KEY,
            "models": [{"name": A_CHAT_MODEL, "type": "chat"}, {"name": A_EMBED_MODEL, "type": "embedding"}],
        }
        _ok(call(client, "PUT", PROVIDERS, a.token, {}, body=body), "A saves a provider")
        _ok(call(client, "PATCH", MODELS_DEFAULT, a.token, {}, body={"embedding": a_embed_id()}), "A chooses its embedding default")
        world.a_team_dataset = _ok(call(client, "POST", DATASETS, a.token, {}, body={"name": A_TEAM_DATASET, "permission": "team"}), "A creates a team dataset")["data"]
        world.a_private_dataset = _ok(call(client, "POST", DATASETS, a.token, {}, body={"name": A_PRIVATE_DATASET}), "A creates a private dataset")["data"]
        # The normal member creates a private dataset of its own in A's workspace: it is visible to nobody else, the owner included (D-27).
        world.a_normal_private_dataset = _ok(
            call(client, "POST", DATASETS, normal.token, {}, body={"name": A_NORMAL_PRIVATE_DATASET, "tenant_id": a.tenant_id}), "the normal member creates a private dataset in A"
        )["data"]
        # Documents go in through the real upload route: two into the team dataset, one into the private one.
        plan = (
            (world.a_team_dataset, world.a_team_documents, ("matrix-team-one.pdf", "matrix-team-two.pdf")),
            (world.a_private_dataset, world.a_private_documents, ("matrix-private.pdf",)),
        )
        for dataset, store, names in plan:
            for name in names:
                store.extend(_ok(upload_file(world, a.token, str(dataset["id"]), name=name), f"A uploads {name}")["data"])
        world.a_text_document = _ok(
            world.client.post(
                UPLOAD, headers=bearer(a.token), params={"dataset_id": str(world.a_team_dataset["id"])},
                files=[("file", ("matrix-text.txt", text_bytes("matrix"), "text/plain"))], timeout=60.0,
            ),
            "A uploads a text file",
        )["data"][0]
        # Assistants through the real route: one shared with the team and bound to the team dataset, one private to the owner.
        chat = {"llm_id": a_chat_id()}
        world.a_team_chat = _ok(
            call(client, "POST", CHATS, a.token, {}, body={"name": A_TEAM_CHAT, "permission": "team", "kb_ids": [str(world.a_team_dataset["id"])], **chat}), "A creates a team assistant"
        )["data"]
        world.a_private_chat = _ok(call(client, "POST", CHATS, a.token, {}, body={"name": A_PRIVATE_CHAT, **chat}), "A creates a private assistant")["data"]
        world.a_team_session = _ok(call(client, "POST", f"{CHATS}/{world.a_team_chat['id']}/sessions", a.token, {}, body={"name": "matrix session"}), "A creates a team chat session")["data"]
        world.a_team_message_id = uuid.uuid4().hex
        seed_message = {"id": world.a_team_message_id, "role": "assistant", "content": "matrix answer", "finish": "complete", "created_at": "2026-10-24T00:00:00Z"}
        sql("UPDATE `conversation` SET `message` = %s WHERE `id` = %s", (json.dumps([seed_message]), world.a_team_session["id"]))
        world.a_parsed_chunks = seed_chunks(world, CHUNK_SEED_COUNT)
        world.a_log_id, world.a_task_id = seed_parse_artifacts(world)
        from test.helpers.document_assets import owned_image

        owned_image(world)
    return world


CHUNK_SEED_COUNT = 3
CHUNK_SEED_TEXTS = ("matrix alpha ledger", "matrix beta ledger", "matrix gamma ledger")


def seed_chunks(world: World, count: int) -> list[str]:
    """Parsed-looking chunks for A's second team document, written straight into the real index from the host with correct vectors.

    The totals are set with plain SQL as ``settle_totals`` would. No provider call is made, and the workspace's cleanup removes the index rows.
    """
    from common.doc_store.doc_store_base import index_name
    from common.settings import load_settings
    from rag.chunking.types import Chunk
    from rag.nlp.token_count import count_tokens
    from rag.svr.chunk_doc import build_row
    from rag.utils.es_conn import get_doc_store

    assert world.fake is not None
    dimension = world.fake.embedding_dim
    dataset_id, doc = str(world.a_team_dataset["id"]), world.a_parsed_document
    store = get_doc_store(load_settings())
    index = index_name(world.a.tenant_id)
    store.create_idx(index, dataset_id, dimension, "naive")
    rows = []
    for i in range(count):
        text = CHUNK_SEED_TEXTS[i % len(CHUNK_SEED_TEXTS)]
        vector = [1.0 if axis == i % dimension else 0.0 for axis in range(dimension)]
        chunk = Chunk(text, (), {}, count_tokens(text), i)
        rows.append(
            build_row(chunk, index=i, doc_id=str(doc["id"]), kb_id=dataset_id, doc_name=str(doc["name"]), task_id="matrix", from_page=0, to_page=1000000, vector=vector, enabled=True)
        )
    assert store.insert(rows, index, dataset_id) == []
    tokens = sum(int(r["token_num_int"]) for r in rows)
    sql("UPDATE `document` SET `chunk_num` = %s, `token_num` = %s WHERE `id` = %s", (count, tokens, doc["id"]))
    sql("UPDATE `knowledgebase` SET `chunk_num` = `chunk_num` + %s, `token_num` = `token_num` + %s WHERE `id` = %s", (count, tokens, dataset_id))
    return [str(r["id"]) for r in rows]


# --- targets and builders (rows with path parameters) -----------------------------------------------------------


@dataclass
class Target:
    """How to replay one row against A's resource with arbitrary ids."""

    real: dict[str, str]  # placeholder -> the id of A's real resource
    send: Callable[..., httpx.Response]  # (client, token, ids, *, query=None, extra_body=None) -> response
    snapshot: Callable[[], Any]  # reads the resource back as A


Builder = Callable[[World], Target]
NoIdCheck = Callable[[World], None]


def _sender(
    method: str, template: str, body: Mapping[str, Any] | None = None, *, extra_fields: Collection[str] | None = None
) -> Callable[..., httpx.Response]:
    """``extra_fields`` limits the smuggled body fields to those the route's request model accepts (the Python provider routes
    answer 400 to an unknown field, by design: mass assignment is refused before any lookup). ``None`` passes everything."""

    def send(client: httpx.Client, token: str, ids: Mapping[str, str], *, query: Mapping[str, str] | None = None, extra_body: Mapping[str, Any] | None = None) -> httpx.Response:
        if extra_body is not None and extra_fields is not None:
            extra_body = {k: v for k, v in extra_body.items() if k in extra_fields}
        return call(client, method, template, token, ids, body=body, query=query, extra_body=extra_body)

    return send


def _delete_token(w: World) -> Target:
    return Target({"token": str(w.a_tokens[0]["token"])}, _sender("DELETE", TOKENS + "/{token}"), w.snapshot_tokens)


def _list_members(w: World) -> Target:
    return Target({"tenant_id": w.a.tenant_id}, _sender("GET", "/api/v1/tenants/{tenant_id}/users"), w.snapshot_members)


def _invite(w: World) -> Target:
    return Target({"tenant_id": w.a.tenant_id}, _sender("POST", "/api/v1/tenants/{tenant_id}/users", {"email": w.spare.email}), w.snapshot_members)


def _remove(w: World) -> Target:
    return Target({"tenant_id": w.a.tenant_id}, _sender("DELETE", "/api/v1/tenants/{tenant_id}/users", {"user_id": w.victim.user_id}), w.snapshot_members)


def _respond(w: World) -> Target:
    return Target({"tenant_id": w.a.tenant_id}, _sender("PATCH", "/api/v1/tenants/{tenant_id}", {"action": "accept"}), w.snapshot_members)


def _change_role(w: World) -> Target:
    return Target(
        {"tenant_id": w.a.tenant_id, "user_id": w.victim.user_id},
        _sender("PATCH", "/api/v1/tenants/{tenant_id}/users/{user_id}", {"role": "admin"}),
        w.snapshot_members,
    )


def _provider_target(w: World, method: str, template: str, body: Mapping[str, Any] | None = None, instance: bool = False) -> Target:
    real = {"provider": PROVIDER_SLUG, **({"instance": "default"} if instance else {})}
    return Target(real, _sender(method, template, body, extra_fields={"tenant_id"}), w.snapshot_providers)


def _delete_provider(w: World) -> Target:
    return _provider_target(w, "DELETE", PROVIDERS + "/{provider}")


def _provider_models(w: World) -> Target:
    return _provider_target(w, "GET", PROVIDERS + "/{provider}/models")


def _add_instance(w: World) -> Target:
    return _provider_target(w, "POST", PROVIDERS + "/{provider}/instances", {"models": [{"name": "matrix-extra-chat", "type": "chat"}]})


def _provider_instance(w: World) -> Target:
    return _provider_target(w, "GET", PROVIDERS + "/{provider}/instances/{instance}", instance=True)


def _dataset_detail(w: World) -> Target:
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("GET", DATASETS + "/{dataset_id}", extra_fields=set()), w.snapshot_datasets)


def _seed_dataset_job(w: World) -> str:
    from api.db.database import DB
    from api.db.models import DatasetJob

    job_id = uuid.uuid4().hex
    with DB.connection_context():
        DatasetJob.create(id=job_id, tenant_id=w.a.tenant_id, kb_id=str(w.a_team_dataset["id"]), created_by=w.a.user_id,
                          job_type="enrich", status="done", digest="0" * 64, generation=uuid.uuid4().hex,
                          snapshot=[], config={}, total=0, progress_msg="Completed.")
    return job_id


def _start_dataset_job(w: World) -> Target:
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("POST", DATASETS + "/{dataset_id}/jobs", {"type": "raptor"}, extra_fields=set()), w.snapshot_datasets)


def _list_dataset_jobs(w: World) -> Target:
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("GET", DATASETS + "/{dataset_id}/jobs", extra_fields=set()), w.snapshot_datasets)


def _get_dataset_job(w: World) -> Target:
    return Target({"dataset_id": str(w.a_team_dataset["id"]), "job_id": _seed_dataset_job(w)},
                  _sender("GET", DATASETS + "/{dataset_id}/jobs/{job_id}", extra_fields=set()), w.snapshot_datasets)


def _cancel_dataset_job(w: World) -> Target:
    return Target({"dataset_id": str(w.a_team_dataset["id"]), "job_id": _seed_dataset_job(w)},
                  _sender("POST", DATASETS + "/{dataset_id}/jobs/{job_id}/cancel", extra_fields=set()), w.snapshot_datasets)


def _dataset_alterations(w: World) -> Target:
    return Target({"dataset_id": str(w.a_team_dataset["id"])},
                  _sender("GET", DATASETS + "/{dataset_id}/artifacts/alteration", extra_fields=set()), w.snapshot_datasets)


def _delete_raptor(w: World) -> Target:
    return Target({"dataset_id": str(w.a_team_dataset["id"]), "index_type": "raptor"},
                  _sender("DELETE", DATASETS + "/{dataset_id}/{index_type}", extra_fields=set()), w.snapshot_datasets)


def _update_dataset(w: World) -> Target:
    """PUT on A's team dataset: only its visibility keeps an outsider from it. The model takes only its own fields, so nothing else is smuggled in."""
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("PUT", DATASETS + "/{dataset_id}", {"description": "matrix-rewrite"}, extra_fields=set()), w.snapshot_datasets)


def _list_dataset_tags(w: World) -> Target:
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("GET", DATASETS + "/{dataset_id}/tags", extra_fields=set()), w.snapshot_datasets)


def _delete_dataset_tags(w: World) -> Target:
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("DELETE", DATASETS + "/{dataset_id}/tags", {"tags": ["matrix-unused-tag"]}, extra_fields=set()), w.snapshot_datasets)


def _metadata_config(w: World) -> Target:
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("GET", DATASETS + "/{dataset_id}/metadata/config", extra_fields=set()), w.snapshot_datasets)


def _edit_document_metadata(w: World) -> Target:
    body = {"document_ids": [str(w.a_team_documents[0]["id"])], "metadata": {"matrix_note": "private"}, "mode": "merge"}
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("PATCH", DATASETS + "/{dataset_id}/documents/metadatas", body, extra_fields=set()), w.snapshot_documents)


def _list_documents(w: World) -> Target:
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("GET", DATASETS + "/{dataset_id}/documents", extra_fields=set()), w.snapshot_documents)


def _delete_documents(w: World) -> Target:
    body = {"ids": [str(w.a_team_documents[0]["id"])]}  # a real document of A: only the dataset's visibility keeps an outsider from it
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("DELETE", DATASETS + "/{dataset_id}/documents", body, extra_fields=set()), w.snapshot_documents)


def _parse_documents(w: World) -> Target:
    """Parse A's real document: only the dataset's visibility keeps an outsider from starting work or spending A's embedding quota."""
    body = {"doc_ids": [str(w.a_team_documents[0]["id"])], "run": "1"}
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("POST", DATASETS + "/{dataset_id}/documents/parse", body, extra_fields=set()), w.snapshot_documents)


def _document_detail(w: World) -> Target:
    ids = {"dataset_id": str(w.a_team_dataset["id"]), "doc_id": str(w.a_team_documents[0]["id"])}
    return Target(ids, _sender("GET", DATASETS + "/{dataset_id}/documents/{doc_id}", extra_fields=set()), w.snapshot_documents)


def _update_document(w: World) -> Target:
    """PATCH on A's real document: only the dataset's visibility keeps an outsider from changing how it is chunked."""
    ids = {"dataset_id": str(w.a_team_dataset["id"]), "doc_id": str(w.a_team_documents[0]["id"])}
    body = {"parser_config": {"chunk_token_num": 64}}
    return Target(ids, _sender("PATCH", DATASETS + "/{dataset_id}/documents/{doc_id}", body, extra_fields=set()), w.snapshot_documents)


def _batch_update_status(w: World) -> Target:
    """Switch A's real document off: only the dataset's visibility keeps an outsider from hiding it from search. ``enabled`` is in the snapshot."""
    body = {"doc_ids": [str(w.a_team_documents[0]["id"])], "status": "0"}
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("POST", DATASETS + "/{dataset_id}/documents/batch-update-status", body, extra_fields=set()), w.snapshot_documents)


def _chunk_ids(w: World, with_chunk: bool = False) -> dict[str, str]:
    ids = {"dataset_id": str(w.a_team_dataset["id"]), "doc_id": str(w.a_parsed_document["id"])}
    if with_chunk:
        ids["chunk_id"] = w.a_parsed_chunks[0]
    return ids


def _list_chunks(w: World) -> Target:
    return Target(_chunk_ids(w), _sender("GET", DATASETS + "/{dataset_id}/documents/{doc_id}/chunks", extra_fields=set()), w.snapshot_chunks)


def _create_chunk(w: World) -> Target:
    """Add a chunk to A's real parsed document: only the dataset's visibility keeps an outsider from spending A's embedding quota and writing to A's index."""
    return Target(_chunk_ids(w), _sender("POST", DATASETS + "/{dataset_id}/documents/{doc_id}/chunks", {"content_with_weight": "x"}, extra_fields=set()), w.snapshot_chunks)


def _patch_chunk(w: World) -> Target:
    """Switch one of A's real chunks off: only the dataset's visibility keeps an outsider from hiding it from search. ``enabled`` is in the snapshot."""
    return Target(
        _chunk_ids(w, True),
        _sender("PATCH", DATASETS + "/{dataset_id}/documents/{doc_id}/chunks/{chunk_id}", {"available": False}, extra_fields=set()),
        w.snapshot_chunks,
    )


def _ingestion_summary(w: World) -> Target:
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("GET", DATASETS + "/{dataset_id}/ingestions/summary", extra_fields=set()), w.snapshot_ingestion)


def _ingestion_logs(w: World) -> Target:
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("GET", DATASETS + "/{dataset_id}/ingestions", extra_fields=set()), w.snapshot_ingestion)


def _ingestion_log(w: World) -> Target:
    ids = {"dataset_id": str(w.a_team_dataset["id"]), "log_id": w.a_log_id}
    return Target(ids, _sender("GET", DATASETS + "/{dataset_id}/ingestions/{log_id}", extra_fields=set()), w.snapshot_ingestion)


def _embedding_check(w: World) -> Target:
    """The probe spends A's embedding quota: only the dataset's visibility keeps an outsider from using it."""
    return Target({"dataset_id": str(w.a_team_dataset["id"])}, _sender("POST", DATASETS + "/{dataset_id}/embedding/check", {"embd_id": None}, extra_fields=set()), w.snapshot_ingestion)


def _page_image(w: World) -> Target:
    """Read page 1 of A's real PDF: only the dataset's visibility keeps an outsider from the rendered page."""
    ids = {"dataset_id": str(w.a_team_dataset["id"]), "doc_id": str(w.a_team_documents[0]["id"]), "n": "1"}
    return Target(ids, _sender("GET", DATASETS + "/{dataset_id}/documents/{doc_id}/pages/{n}/image", extra_fields=set()), w.snapshot_documents)


def _document_image(w: World) -> Target:
    from test.helpers.document_assets import owned_image

    return Target({"image_id": owned_image(w)}, _sender("GET", "/api/v1/documents/images/{image_id}", extra_fields=set()), w.snapshot_assets)


def _document_artifact(w: World) -> Target:
    from test.helpers.dataset_artifacts import owned_artifact

    return Target({"filename": owned_artifact(w)},
                  _sender("GET", "/api/v1/documents/artifact/{filename}", extra_fields=set()), w.snapshot_assets)


def _document_content(w: World) -> Target:
    ids = {"dataset_id": str(w.a_team_dataset["id"]), "doc_id": str(w.a_team_documents[0]["id"])}
    return Target(ids, _sender("GET", DATASETS + "/{dataset_id}/documents/{doc_id}/content", extra_fields=set()), w.snapshot_documents)


def _chat_detail(w: World) -> Target:
    return Target({"chat_id": str(w.a_team_chat["id"])}, _sender("GET", CHATS + "/{chat_id}", extra_fields=set()), w.snapshot_chats)


def _update_chat(w: World) -> Target:
    """PUT on A's team assistant: only its visibility keeps an outsider from it. The model takes only its own fields, so nothing else is smuggled in."""
    return Target({"chat_id": str(w.a_team_chat["id"])}, _sender("PUT", CHATS + "/{chat_id}", {"top_n": 3}, extra_fields=set()), w.snapshot_chats)


def _delete_chat(w: World) -> Target:
    return Target({"chat_id": str(w.a_team_chat["id"])}, _sender("DELETE", CHATS + "/{chat_id}", extra_fields=set()), w.snapshot_chats)


def _session_ids(w: World) -> dict[str, str]:
    return {"chat_id": str(w.a_team_chat["id"]), "session_id": str(w.a_team_session["id"]), "message_id": w.a_team_message_id}


def _create_session(w: World) -> Target:
    return Target({"chat_id": str(w.a_team_chat["id"])}, _sender("POST", CHATS + "/{chat_id}/sessions", {"name": "matrix new session"}, extra_fields=set()), w.snapshot_chats)


def _list_sessions(w: World) -> Target:
    return Target({"chat_id": str(w.a_team_chat["id"])}, _sender("GET", CHATS + "/{chat_id}/sessions", extra_fields=set()), w.snapshot_chats)


def _get_session(w: World) -> Target:
    return Target(_session_ids(w), _sender("GET", CHATS + "/{chat_id}/sessions/{session_id}", extra_fields=set()), w.snapshot_chats)


def _delete_session(w: World) -> Target:
    return Target(_session_ids(w), _sender("DELETE", CHATS + "/{chat_id}/sessions/{session_id}", extra_fields=set()), w.snapshot_chats)


def _feedback(w: World) -> Target:
    return Target(_session_ids(w), _sender("POST", CHATS + "/{chat_id}/sessions/{session_id}/messages/{message_id}/feedback", {"thumb": "up"}, extra_fields=set()), w.snapshot_chats)


def _task_status(w: World) -> Target:
    return Target({"task_id": w.a_task_id}, _sender("GET", "/v1/task/status/{task_id}", extra_fields=set()), w.snapshot_ingestion)


BUILDERS: dict[str, Builder] = {
    "POST /api/v1/datasets/{dataset_id}/jobs": _start_dataset_job,
    "GET /api/v1/datasets/{dataset_id}/jobs": _list_dataset_jobs,
    "GET /api/v1/datasets/{dataset_id}/jobs/{job_id}": _get_dataset_job,
    "POST /api/v1/datasets/{dataset_id}/jobs/{job_id}/cancel": _cancel_dataset_job,
    "GET /api/v1/datasets/{dataset_id}/artifacts/alteration": _dataset_alterations,
    "DELETE /api/v1/datasets/{dataset_id}/{index_type}": _delete_raptor,
    "GET /api/v1/datasets/{dataset_id}/metadata/config": _metadata_config,
    "PATCH /api/v1/datasets/{dataset_id}/documents/metadatas": _edit_document_metadata,
    "GET /api/v1/datasets/{dataset_id}/tags": _list_dataset_tags,
    "DELETE /api/v1/datasets/{dataset_id}/tags": _delete_dataset_tags,
    "GET /api/v1/documents/images/{image_id}": _document_image,
    "GET /api/v1/documents/artifact/{filename}": _document_artifact,
    "POST /api/v1/chats/{chat_id}/sessions": _create_session,
    "GET /api/v1/chats/{chat_id}/sessions": _list_sessions,
    "GET /api/v1/chats/{chat_id}/sessions/{session_id}": _get_session,
    "DELETE /api/v1/chats/{chat_id}/sessions/{session_id}": _delete_session,
    "POST /api/v1/chats/{chat_id}/sessions/{session_id}/messages/{message_id}/feedback": _feedback,
    "GET /api/v1/chats/{chat_id}": _chat_detail,
    "PUT /api/v1/chats/{chat_id}": _update_chat,
    "DELETE /api/v1/chats/{chat_id}": _delete_chat,
    "GET /api/v1/datasets/{dataset_id}/documents/{doc_id}/pages/{n}/image": _page_image,
    "GET /api/v1/datasets/{dataset_id}/documents/{doc_id}/content": _document_content,
    "GET /api/v1/datasets/{dataset_id}/ingestions/summary": _ingestion_summary,
    "GET /api/v1/datasets/{dataset_id}/ingestions": _ingestion_logs,
    "GET /api/v1/datasets/{dataset_id}/ingestions/{log_id}": _ingestion_log,
    "POST /api/v1/datasets/{dataset_id}/embedding/check": _embedding_check,
    "GET /v1/task/status/{task_id}": _task_status,
    "GET /api/v1/datasets/{dataset_id}/documents/{doc_id}/chunks": _list_chunks,
    "POST /api/v1/datasets/{dataset_id}/documents/{doc_id}/chunks": _create_chunk,
    "PATCH /api/v1/datasets/{dataset_id}/documents/{doc_id}/chunks/{chunk_id}": _patch_chunk,
    "GET /api/v1/datasets/{dataset_id}": _dataset_detail,
    "PUT /api/v1/datasets/{dataset_id}": _update_dataset,
    "GET /api/v1/datasets/{dataset_id}/documents": _list_documents,
    "DELETE /api/v1/datasets/{dataset_id}/documents": _delete_documents,
    "POST /api/v1/datasets/{dataset_id}/documents/parse": _parse_documents,
    "POST /api/v1/datasets/{dataset_id}/documents/batch-update-status": _batch_update_status,
    "GET /api/v1/datasets/{dataset_id}/documents/{doc_id}": _document_detail,
    "PATCH /api/v1/datasets/{dataset_id}/documents/{doc_id}": _update_document,
    "DELETE /api/v1/providers/{provider}": _delete_provider,
    "GET /api/v1/providers/{provider}/models": _provider_models,
    "POST /api/v1/providers/{provider}/instances": _add_instance,
    "GET /api/v1/providers/{provider}/instances/{instance}": _provider_instance,
    "DELETE /api/v1/system/tokens/{token}": _delete_token,
    "GET /api/v1/tenants/{tenant_id}/users": _list_members,
    "POST /api/v1/tenants/{tenant_id}/users": _invite,
    "DELETE /api/v1/tenants/{tenant_id}/users": _remove,
    "PATCH /api/v1/tenants/{tenant_id}": _respond,
    "PATCH /api/v1/tenants/{tenant_id}/users/{user_id}": _change_role,
}


# --- list-isolation checks (rows without a path parameter) -------------------------------------------------------


def _assert_no_a_data(text: str, w: World, what: str) -> None:
    leaked = [v for v in w.a_identifiers() if v in text]
    assert not leaked, f"{what} contains {len(leaked)} value(s) that belong to tenant A"


def check_tokens_list(w: World) -> None:
    """GET /api/v1/system/tokens: the list is the caller's tenant's, whatever id the request carries."""
    before = w.snapshot_tokens()
    created_b = _ok(call(w.client, "POST", TOKENS, w.b.token, {}), "B creates a token")["data"]
    smuggle = {"tenant_id": w.a.tenant_id, "user_id": w.a.user_id, "owner_id": w.a.user_id}
    for who, label in ((w.b, "B"), (w.pending, "the pending invitee"), (w.victim, "a member of A (their own tenant)"), (w.admin, "an admin of A (their own tenant)")):
        for query in (None, smuggle):
            resp = call(w.client, "GET", TOKENS, who.token, {}, query={"page_size": "100", **(query or {})})
            assert resp.status_code == 200, resp.text
            _assert_no_a_data(resp.text, w, f"the token list of {label}")
    listed_b = [t["token"] for t in w.list_tokens(w.b)]
    assert created_b["token"] in listed_b
    assert call(w.client, "GET", TOKENS, w.b_api_token, {}).status_code == 401, "an API token cannot manage tokens"
    assert w.snapshot_tokens() == before


def check_tokens_create(w: World) -> None:
    """POST /api/v1/system/tokens: B creates in B's tenant only, whatever B sends; A's list does not change."""
    before = w.snapshot_tokens()
    forced = "ragflow-" + "Z" * 43
    for extra in (None, {"tenant_id": w.a.tenant_id, "token": forced, "beta": "0" * 32, "dialog_id": w.a.user_id}):
        resp = call(w.client, "POST", TOKENS, w.b.token, {}, extra_body=extra, query={"tenant_id": w.a.tenant_id} if extra else None)
        created = _ok(resp, "B creates a token")["data"]
        assert created["token"] != forced, "a client-chosen token value must be ignored"
        assert created["token"] in [t["token"] for t in w.list_tokens(w.b)]
        assert created["token"] not in [t["token"] for t in w.list_tokens(w.a)]
        assert w.a.tenant_id not in resp.text
    assert call(w.client, "POST", TOKENS, w.b_api_token, {}).status_code == 401, "an API token cannot create tokens"
    assert w.snapshot_tokens() == before


def _credential_free(text: str) -> bool:
    keys = _keys_of(json.loads(text))
    return keys.isdisjoint(CREDENTIAL_KEYS)


def _keys_of(node: Any) -> set[str]:
    found: set[str] = set()
    if isinstance(node, dict):
        for key, value in node.items():
            found.add(str(key))
            found |= _keys_of(value)
    elif isinstance(node, list):
        for item in node:
            found |= _keys_of(item)
    return found


def check_providers_list(w: World) -> None:
    """GET /api/v1/providers: the list is the caller's workspace's, whatever workspace id the request carries; credentials are role-gated."""
    before = w.snapshot_providers()
    smuggle = {"tenant_id": w.a.tenant_id, "user_id": w.a.user_id, "owner_id": w.a.user_id}
    own_b = w.list_providers(w.b)
    assert own_b.status_code == 200, own_b.text
    for who, label in ((w.b, "B"), (w.pending, "the pending invitee")):
        resp = w.list_providers(who, **smuggle)
        assert triple(resp) == NOT_FOUND, f"{label} naming tenant A's workspace must get the one not-found answer: {triple(resp)}"
        _assert_no_a_data(resp.text, w, f"the provider list {label} asked for in A's name")
        plain = w.list_providers(who, page_size="100")
        assert plain.status_code == 200, plain.text
        _assert_no_a_data(plain.text, w, f"the provider list of {label}")
    assert w.list_providers(w.b).text == own_b.text, "B's own list is unchanged by the smuggled requests"
    # A's members read A's list without credentials; the owner's holds them.
    for member in (w.normal, w.admin, w.victim):
        resp = w.list_providers(member, tenant_id=w.a.tenant_id)
        assert resp.status_code == 200, resp.text
        assert A_CHAT_MODEL in resp.text, "a member of A sees A's models"
        if member is w.admin:
            assert not _credential_free(resp.text), "an admin sees the address and last4"
        else:
            assert _credential_free(resp.text), "a normal member sees no address and no last4"
        assert A_PROVIDER_KEY not in resp.text
    # an API token reads the list, but never the credentials, although it inherits the owner's role (D-26)
    as_token = call(w.client, "GET", PROVIDERS, str(w.a_tokens[0]["token"]), {})
    assert as_token.status_code == 200 and A_CHAT_MODEL in as_token.text, as_token.text
    assert _credential_free(as_token.text), "an API token's list carries no address and no last4"
    assert not _credential_free(w.list_providers(w.a).text), "the same list as the owner holds them"
    assert triple(call(w.client, "GET", PROVIDERS, str(w.a_tokens[0]["token"]), {}, query={"tenant_id": w.b.tenant_id})) == NOT_FOUND, "a token is pinned to its own workspace"
    assert w.snapshot_providers() == before


def _provider_body(w: World, models: list[str], key: str, **extra: Any) -> dict[str, Any]:
    assert w.fake is not None
    return {"provider": COMPAT, "base_url": w.fake.stack_base_url, "api_key": key, "models": [{"name": m, "type": "chat"} for m in models], **extra}


def check_providers_save(w: World) -> None:
    """PUT /api/v1/providers: B can neither write into A's workspace nor change what A has; an API token cannot write keys at all."""
    assert w.fake is not None
    before, snapshot = w.snapshot_providers(), w.snapshot()
    w.fake.reset()
    for who, label in ((w.b, "B"), (w.pending, "the pending invitee")):
        resp = call(w.client, "PUT", PROVIDERS, who.token, {}, body=_provider_body(w, ["matrix-b-chat"], B_PROVIDER_KEY, tenant_id=w.a.tenant_id))
        assert triple(resp) == NOT_FOUND, f"{label}: {triple(resp)}"
        _assert_no_a_data(resp.text, w, f"the refused write of {label}")
    assert w.fake.requests == [], "a refused foreign write never reaches the provider"
    assert w.snapshot_providers() == before

    own = call(w.client, "PUT", PROVIDERS, w.b.token, {}, body=_provider_body(w, ["matrix-b-chat"], B_PROVIDER_KEY, user_id=w.a.user_id))
    assert own.status_code == 400, "an unknown body field is refused, not ignored"
    own = call(w.client, "PUT", PROVIDERS, w.b.token, {}, body=_provider_body(w, ["matrix-b-chat"], B_PROVIDER_KEY))
    created = _ok(own, "B saves in B's own workspace")["data"]
    assert created["configured"] is True and B_PROVIDER_KEY not in own.text
    _assert_no_a_data(own.text, w, "B's own save")
    listed_b = w.list_providers(w.b)
    assert "matrix-b-chat" in listed_b.text
    _assert_no_a_data(listed_b.text, w, "B's list after saving")
    assert w.snapshot_providers() == before, "B's save changed nothing of A's"
    assert w.snapshot()["providers"] == snapshot["providers"]

    for token, label in ((w.b_api_token, "B's API token"), (str(w.a_tokens[0]["token"]), "A's API token")):
        resp = call(w.client, "PUT", PROVIDERS, token, {}, body=_provider_body(w, ["matrix-api-chat"], B_PROVIDER_KEY))
        assert resp.status_code == 401, f"{label} must not write keys"
    assert w.snapshot_providers() == before


def _refused_as_unavailable(resp: httpx.Response, what: str) -> None:
    assert resp.status_code == 400, f"{what}: HTTP {resp.status_code}"
    assert resp.json()["data"]["reason"] == "model_unavailable", what


def check_models_list(w: World) -> None:
    """GET /api/v1/models: the list is the caller's workspace's whatever workspace id the request carries; no credential field, ever."""
    before = w.snapshot_models()
    smuggle = {"tenant_id": w.a.tenant_id, "user_id": w.a.user_id, "owner_id": w.a.user_id}
    own_b = call(w.client, "GET", MODELS, w.b.token, {})
    assert own_b.status_code == 200, own_b.text
    _assert_no_a_data(own_b.text, w, "B's own model list")
    for who, label in ((w.b, "B"), (w.pending, "the pending invitee")):
        resp = call(w.client, "GET", MODELS, who.token, {}, query=smuggle)
        assert triple(resp) == NOT_FOUND, f"{label} naming tenant A's workspace must get the one not-found answer: {triple(resp)}"
        _assert_no_a_data(resp.text, w, f"the model list {label} asked for in A's name")
        plain = call(w.client, "GET", MODELS, who.token, {}, query={"type": "embedding"})
        assert plain.status_code == 200, plain.text
        _assert_no_a_data(plain.text, w, f"the embedding models of {label}")
    assert call(w.client, "GET", MODELS, w.b.token, {}).text == own_b.text, "B's own list is unchanged by the smuggled requests"
    for member in (w.normal, w.admin, w.victim):
        resp = call(w.client, "GET", MODELS, member.token, {}, query={"tenant_id": w.a.tenant_id})
        assert resp.status_code == 200, resp.text
        assert A_CHAT_MODEL in resp.text and A_EMBED_MODEL in resp.text, "a member of A sees A's models"
        assert _credential_free(resp.text) and A_PROVIDER_KEY not in resp.text
    a_token = str(w.a_tokens[0]["token"])
    as_token = call(w.client, "GET", MODELS, a_token, {})
    assert as_token.status_code == 200 and A_CHAT_MODEL in as_token.text and _credential_free(as_token.text)
    assert triple(call(w.client, "GET", MODELS, a_token, {}, query={"tenant_id": w.b.tenant_id})) == NOT_FOUND, "a token is pinned to its own workspace"
    assert triple(call(w.client, "GET", MODELS, w.b_api_token, {}, query={"tenant_id": w.a.tenant_id})) == NOT_FOUND
    assert w.snapshot_models() == before


def check_parser_backends(w: World) -> None:
    """GET /api/v1/parser-backends: which PDF services A may use is answered to A only; the operator's workspace lists never appear."""
    smuggle = {"tenant_id": w.a.tenant_id, "user_id": w.a.user_id, "owner_id": w.a.user_id}
    for who, label in ((w.b, "B"), (w.pending, "the pending invitee")):
        resp = call(w.client, "GET", PARSER_BACKENDS, who.token, {}, query=smuggle)
        assert triple(resp) == NOT_FOUND, f"{label}: {triple(resp)}"
        own = call(w.client, "GET", PARSER_BACKENDS, who.token, {})
        assert own.status_code == 200 and set(own.json()["data"]) == {"available"}, own.text
        _assert_no_a_data(own.text, w, f"the parser list of {label}")
    for member in (w.normal, w.admin, w.victim):
        resp = call(w.client, "GET", PARSER_BACKENDS, member.token, {}, query={"tenant_id": w.a.tenant_id})
        assert resp.status_code == 200 and w.a.tenant_id not in resp.text, resp.text
    a_token = str(w.a_tokens[0]["token"])
    assert call(w.client, "GET", PARSER_BACKENDS, a_token, {}).status_code == 200
    assert triple(call(w.client, "GET", PARSER_BACKENDS, a_token, {}, query={"tenant_id": w.b.tenant_id})) == NOT_FOUND, "a token is pinned to its own workspace"
    assert triple(call(w.client, "GET", PARSER_BACKENDS, w.b_api_token, {}, query={"tenant_id": w.a.tenant_id})) == NOT_FOUND


def check_models_default_get(w: World) -> None:
    """GET /api/v1/models/default: another workspace's defaults are the one not-found answer; B's own hold none of A's ids."""
    before = w.snapshot_defaults()
    assert before["embedding"] == a_embed_id(), "A chose its embedding default when the world was built"
    smuggle = {"tenant_id": w.a.tenant_id, "user_id": w.a.user_id, "owner_id": w.a.user_id}
    for who, label in ((w.b, "B"), (w.pending, "the pending invitee")):
        resp = call(w.client, "GET", MODELS_DEFAULT, who.token, {}, query=smuggle)
        assert triple(resp) == NOT_FOUND, f"{label}: {triple(resp)}"
        _assert_no_a_data(resp.text, w, f"the defaults {label} asked for in A's name")
        own = call(w.client, "GET", MODELS_DEFAULT, who.token, {})
        assert own.status_code == 200, own.text
        _assert_no_a_data(own.text, w, f"the defaults of {label}")
        assert a_embed_id() not in own.text
    for member in (w.normal, w.admin, w.victim):
        resp = call(w.client, "GET", MODELS_DEFAULT, member.token, {}, query={"tenant_id": w.a.tenant_id})
        assert resp.status_code == 200 and resp.json()["data"] == before, resp.text
    a_token = str(w.a_tokens[0]["token"])
    assert call(w.client, "GET", MODELS_DEFAULT, a_token, {}).json()["data"] == before
    assert triple(call(w.client, "GET", MODELS_DEFAULT, w.b_api_token, {}, query={"tenant_id": w.a.tenant_id})) == NOT_FOUND
    assert w.snapshot_defaults() == before


def check_models_default_patch(w: World) -> None:
    """PATCH /api/v1/models/default: B cannot write into A's workspace, cannot adopt A's model, and a token cannot write at all."""
    before, snapshot = w.snapshot_defaults(), w.snapshot()
    for who, label in ((w.b, "B"), (w.pending, "the pending invitee")):
        resp = call(w.client, "PATCH", MODELS_DEFAULT, who.token, {}, body={"chat": None, "embedding": None, "tenant_id": w.a.tenant_id})
        assert triple(resp) == NOT_FOUND, f"{label}: {triple(resp)}"
        _assert_no_a_data(resp.text, w, f"the refused write of {label}")
    assert w.snapshot_defaults() == before, "a refused foreign write changed nothing"

    # A's composite ids are unavailable in B's own workspace, whatever else the body carries.
    for slot, value in (("embedding", a_embed_id()), ("chat", f"{A_CHAT_MODEL}@{COMPAT}")):
        resp = call(w.client, "PATCH", MODELS_DEFAULT, w.b.token, {}, body={slot: value})
        _refused_as_unavailable(resp, f"B adopts A's {slot} model")
        _assert_no_a_data(resp.text, w, "the refusal of B's attempt to adopt A's model")
    unknown = call(w.client, "PATCH", MODELS_DEFAULT, w.b.token, {}, body={"chat": None, "user_id": w.a.user_id})
    assert unknown.status_code == 400, "an unknown body field is refused, not ignored"
    assert w.snapshot_defaults() == before

    own = call(w.client, "PATCH", MODELS_DEFAULT, w.b.token, {}, body={"chat": None})
    assert _ok(own, "B clears its own chat default")["data"]["chat"] == ""
    _assert_no_a_data(own.text, w, "B's own defaults write")

    denied = call(w.client, "PATCH", MODELS_DEFAULT, w.normal.token, {}, body={"chat": None, "tenant_id": w.a.tenant_id})
    assert denied.status_code == 403, "a normal member of A may read the defaults, not change them"
    for token, label in ((w.b_api_token, "B's API token"), (str(w.a_tokens[0]["token"]), "A's API token")):
        resp = call(w.client, "PATCH", MODELS_DEFAULT, token, {}, body={"chat": None})
        assert resp.status_code == 401, f"{label} must not change defaults"
    assert w.snapshot_defaults() == before
    assert w.snapshot() == snapshot


def check_datasets_list(w: World) -> None:
    """GET /api/v1/datasets: the list is the acting workspace's; a private dataset is its creator's alone, for A's owner-level members too."""
    before = w.snapshot_datasets()
    smuggle = {"tenant_id": w.a.tenant_id, "user_id": w.a.user_id, "owner_id": w.a.user_id}
    own_b = call(w.client, "GET", DATASETS, w.b.token, {})
    assert own_b.status_code == 200, own_b.text
    _assert_no_a_data(own_b.text, w, "B's own dataset list")
    for who, label in ((w.b, "B"), (w.pending, "the pending invitee")):
        resp = call(w.client, "GET", DATASETS, who.token, {}, query=smuggle)
        assert triple(resp) == NOT_FOUND, f"{label} naming tenant A's workspace must get the one not-found answer: {triple(resp)}"
        _assert_no_a_data(resp.text, w, f"the dataset list {label} asked for in A's name")
        plain = call(w.client, "GET", DATASETS, who.token, {}, query={"page_size": "100", "keywords": "matrix"})
        assert plain.status_code == 200, plain.text
        _assert_no_a_data(plain.text, w, f"the dataset list of {label}")
    assert call(w.client, "GET", DATASETS, w.b.token, {}).text == own_b.text, "B's own list is unchanged by the smuggled requests"
    # A's members see the team dataset and never the owner's private one (D-27: no override for anyone).
    for member in (w.normal, w.admin, w.victim):
        resp = call(w.client, "GET", DATASETS, member.token, {}, query={"tenant_id": w.a.tenant_id, "page_size": "100"})
        assert resp.status_code == 200, resp.text
        assert A_TEAM_DATASET in resp.text, "a member of A sees A's team dataset"
        assert A_PRIVATE_DATASET not in resp.text and str(w.a_private_dataset["id"]) not in resp.text, "nobody but its creator sees a private dataset"
    token = str(w.a_tokens[0]["token"])
    as_token = call(w.client, "GET", DATASETS, token, {})
    assert as_token.status_code == 200 and A_TEAM_DATASET in as_token.text, as_token.text
    assert triple(call(w.client, "GET", DATASETS, token, {}, query={"tenant_id": w.b.tenant_id})) == NOT_FOUND, "a token is pinned to its own workspace"
    assert triple(call(w.client, "GET", DATASETS, w.b_api_token, {}, query={"tenant_id": w.a.tenant_id})) == NOT_FOUND
    # A member cannot open the owner's private dataset by its real id either: the one 404 of an absent id.
    absent = triple(call(w.client, "GET", DATASETS + "/{dataset_id}", w.normal.token, {"dataset_id": uuid.uuid4().hex}))
    assert absent == NOT_FOUND
    assert triple(call(w.client, "GET", DATASETS + "/{dataset_id}", w.normal.token, {"dataset_id": str(w.a_private_dataset["id"])})) == absent
    assert triple(call(w.client, "GET", DATASETS + "/{dataset_id}", w.admin.token, {"dataset_id": str(w.a_private_dataset["id"])})) == absent
    assert w.snapshot_datasets() == before


def check_datasets_create(w: World) -> None:
    """POST /api/v1/datasets: B creates nowhere near A, cannot adopt A's embedding model, and nothing mass-assigns; A's datasets do not change."""
    before, snapshot = w.snapshot_datasets(), w.snapshot()
    for who, label in ((w.b, "B"), (w.pending, "the pending invitee")):
        resp = call(w.client, "POST", DATASETS, who.token, {}, body={"name": "matrix-intruder", "tenant_id": w.a.tenant_id})
        assert triple(resp) == NOT_FOUND, f"{label}: {triple(resp)}"
        _assert_no_a_data(resp.text, w, f"the refused creation of {label}")
    resp = call(w.client, "POST", DATASETS, w.b.token, {}, body={"name": "matrix-b-adopts", "embd_id": a_embed_id()})
    _refused_as_unavailable(resp, "B uses A's embedding model")
    _assert_no_a_data(resp.text, w, "the refusal of B's attempt to use A's model")
    nothing = call(w.client, "POST", DATASETS, w.b.token, {}, body={"name": "matrix-b-nodefault"})
    assert nothing.status_code == 400 and nothing.json()["data"]["reason"] == "no_default_embedding", "B has no default; A's is not borrowed"
    _assert_no_a_data(nothing.text, w, "B's creation without a default")
    for field_name in ("created_by", "tenant_embd_id", "doc_num", "id"):
        mass = call(w.client, "POST", DATASETS, w.b.token, {}, body={"name": "matrix-b-mass", field_name: w.a.user_id})
        assert mass.status_code == 400, f"{field_name} cannot be assigned: HTTP {mass.status_code}"
    same_name = call(w.client, "POST", DATASETS, w.b.token, {}, body={"name": A_TEAM_DATASET})
    assert same_name.status_code == 400, "A's dataset names are not visible to B: B's own rules apply (no default model here)"
    for token, label in ((w.b_api_token, "B's API token"),):
        resp = call(w.client, "POST", DATASETS, token, {}, body={"name": "matrix-token", "tenant_id": w.a.tenant_id})
        assert triple(resp) == NOT_FOUND, f"{label} is pinned to B's workspace: {triple(resp)}"
    assert call(w.client, "GET", DATASETS, w.b.token, {}).json()["data"] == {"items": [], "total": 0}, "none of B's refused requests stored a dataset"
    assert w.snapshot_datasets() == before
    assert w.snapshot() == snapshot


def upload_file(w: World, token: str, dataset_id: str, *, query: Mapping[str, str] | None = None, name: str = "matrix-note.pdf") -> httpx.Response:
    """One multipart upload with the bearer under test. The dataset id travels in the query, where the route reads it."""
    w.client.cookies.clear()
    params = {"dataset_id": dataset_id, **(query or {})}
    return w.client.post(UPLOAD, headers=bearer(token), params=params, files=[("file", (name, text_pdf([[f"matrix {uuid.uuid4().hex}"]]), "application/pdf"))], timeout=60.0)


def check_documents_upload(w: World) -> None:
    """POST /api/v1/documents/upload: nobody outside A reaches A's datasets, nothing appears under A's prefix, and a workspace uploads into its own."""
    before = w.snapshot()
    uploaded_ids = [doc["id"] for doc in (*w.a_team_documents, *w.a_private_documents, w.a_text_document)]
    uploaded_keys = {
        key for (key,) in sql("SELECT `location` FROM `document` WHERE `id` IN (%s, %s, %s, %s)", tuple(uploaded_ids))
    }
    assert len(uploaded_keys) == 4 and uploaded_keys <= set(before["objects"]), "A's four original uploads are in storage"
    smuggle = {"tenant_id": w.a.tenant_id, "user_id": w.a.user_id}
    for dataset in (w.a_team_dataset, w.a_private_dataset):
        dataset_id = str(dataset["id"])
        for token, label in ((w.b.token, "B"), (w.pending.token, "the pending invitee"), (w.b_api_token, "B's API token")):
            for query in (None, smuggle):
                resp = upload_file(w, token, dataset_id, query=query)
                assert triple(resp) == NOT_FOUND, f"{label}: {triple(resp)}"
                _assert_no_a_data(resp.text, w, f"the refused upload of {label}")
    absent = triple(upload_file(w, w.b.token, uuid.uuid4().hex))
    assert absent == NOT_FOUND
    for member in (w.normal, w.admin, w.victim):
        assert triple(upload_file(w, member.token, str(w.a_private_dataset["id"]))) == absent, "nobody but the creator reaches a private dataset (D-27)"
    assert triple(upload_file(w, w.b.token, "not-an-id")) == absent
    assert w.snapshot_objects() == before["objects"] and w.snapshot_datasets() == before["datasets"], "no object appeared under A's prefix and no counter moved"

    # A workspace uploads into its own dataset, with a session and with its API token; neither credential reaches the other workspace.
    assert w.registry is not None and w.fake is not None
    own = w.registry.register(prefix="mxu")
    embed = "matrix-u-embed-" + uuid.uuid4().hex[:8]
    saved = {"provider": COMPAT, "base_url": w.fake.stack_base_url, "api_key": "-".join(("matrix", "u", "provider", "key", "0003")), "models": [{"name": embed, "type": "embedding"}]}
    _ok(call(w.client, "PUT", PROVIDERS, own.token, {}, body=saved), "the extra workspace saves a provider")
    made = _ok(call(w.client, "POST", DATASETS, own.token, {}, body={"name": "matrix-own-" + uuid.uuid4().hex[:8], "embd_id": f"{embed}@{COMPAT}"}), "it creates a dataset")["data"]
    uploaded = upload_file(w, own.token, str(made["id"]))
    assert uploaded.status_code == 200 and uploaded.json()["data"][0]["dataset_id"] == made["id"], uploaded.text
    own_token = str(_ok(call(w.client, "POST", TOKENS, own.token, {}), "it creates an API token")["data"]["token"])
    assert upload_file(w, own_token, str(made["id"]), name="by-token.pdf").status_code == 200
    assert len(tenant_object_keys(own.tenant_id)) == 2
    assert triple(upload_file(w, own_token, str(w.a_team_dataset["id"]))) == NOT_FOUND, "a token is pinned to its own workspace"
    assert triple(upload_file(w, str(w.a_tokens[0]["token"]), str(made["id"]))) == NOT_FOUND, "A's token cannot reach another workspace's dataset"
    assert w.snapshot() == before


def check_datasets_delete(w: World) -> None:
    """DELETE /api/v1/datasets: outsiders reach none of A's datasets, alone or mixed with a dataset of their own, and nothing of theirs is deleted either.

    A's own members get 403 for a dataset they did not create and the one 404 for a private dataset of the owner; A's datasets, documents and blobs never change.
    """
    before = w.snapshot()
    assert w.registry is not None and w.fake is not None
    own = w.registry.register(prefix="mxd")
    embed = "matrix-d-embed-" + uuid.uuid4().hex[:8]
    saved = {"provider": COMPAT, "base_url": w.fake.stack_base_url, "api_key": "-".join(("matrix", "d", "provider", "key", "0004")), "models": [{"name": embed, "type": "embedding"}]}
    _ok(call(w.client, "PUT", PROVIDERS, own.token, {}, body=saved), "the extra workspace saves a provider")
    mine = _ok(call(w.client, "POST", DATASETS, own.token, {}, body={"name": "matrix-d-own-" + uuid.uuid4().hex[:8], "embd_id": f"{embed}@{COMPAT}"}), "it creates a dataset")["data"]
    own_token = str(_ok(call(w.client, "POST", TOKENS, own.token, {}), "it creates an API token")["data"]["token"])

    def own_list() -> Any:
        return call(w.client, "GET", DATASETS, own.token, {}).json()["data"]

    own_state = own_list()
    team, private = str(w.a_team_dataset["id"]), str(w.a_private_dataset["id"])
    smuggle = {"tenant_id": w.a.tenant_id}
    absent = triple(call(w.client, "DELETE", DATASETS, w.b.token, {}, body={"ids": [uuid.uuid4().hex]}))
    assert absent == NOT_FOUND
    outsiders = (
        (w.b.token, "B"), (w.pending.token, "the pending invitee"), (w.b_api_token, "B's API token"),
        (own.token, "another workspace's owner"), (own_token, "another workspace's API token"),
    )  # fmt: skip
    for token, label in outsiders:
        for ids in ([team], [private], [team, private], [str(mine["id"]), team], [team, str(mine["id"])]):
            for extra in ({}, smuggle):
                resp = call(w.client, "DELETE", DATASETS, token, {}, body={"ids": ids, **extra})
                assert triple(resp) == NOT_FOUND, f"{label} with {len(ids)} id(s) and {sorted(extra)}: {triple(resp)}"
                _assert_no_a_data(resp.text, w, f"the refused dataset delete of {label}")
        assert own_list() == own_state, f"{label}'s refused requests deleted a dataset of the extra workspace"
    # A's members: a normal member did not create A's datasets (403 for the visible one, the one 404 for the private one); an admin cannot see the private one.
    assert triple(call(w.client, "DELETE", DATASETS, w.normal.token, {}, body={"ids": [team], **smuggle})) == (403, 403, "forbidden")
    assert triple(call(w.client, "DELETE", DATASETS, w.normal.token, {}, body={"ids": [team, private], **smuggle})) == NOT_FOUND, "an invisible id wins over a forbidden one"
    assert triple(call(w.client, "DELETE", DATASETS, w.admin.token, {}, body={"ids": [private], **smuggle})) == NOT_FOUND, "no admin override for a private dataset (D-27)"
    token = str(w.a_tokens[0]["token"])
    for body in ({"ids": [uuid.uuid4().hex]}, {"ids": [team], "tenant_id": w.b.tenant_id}):
        assert triple(call(w.client, "DELETE", DATASETS, token, {}, body=body)) == NOT_FOUND
    assert w.snapshot() == before and own_list() == own_state


def check_datasets_search(w: World) -> None:
    """POST /api/v1/datasets/search: dataset ids ride in the body, so no outsider reaches A's chunks by naming them, with or without naming A's workspace."""
    assert w.fake is not None
    path = DATASETS + "/search"
    team, private = str(w.a_team_dataset["id"]), str(w.a_private_dataset["id"])
    before = w.snapshot_chunks()
    absent = triple(call(w.client, "POST", path, w.a.token, {}, body={"dataset_ids": [uuid.uuid4().hex], "question": "alpha"}))
    assert absent == NOT_FOUND
    w.fake.reset()
    outsiders = (
        (w.b.token, "B"), (w.pending.token, "the pending invitee"), (w.spare.token, "a registered spare"), (w.b_api_token, "B's API token"),
    )  # fmt: skip
    for token, label in outsiders:
        for ids in ([team], [private], [team, private]):
            for extra in ({}, {"tenant_id": w.a.tenant_id}, {"tenant_id": w.b.tenant_id}):
                resp = call(w.client, "POST", path, token, {}, body={"dataset_ids": ids, "question": "alpha", **extra})
                assert triple(resp) == NOT_FOUND, f"{label} with {len(ids)} id(s) and {sorted(extra)}: {triple(resp)}"
                _assert_no_a_data(resp.text, w, f"the refused retrieval test of {label}")
    a_token = str(w.a_tokens[0]["token"])
    for body in ({"dataset_ids": [team], "tenant_id": w.b.tenant_id}, {"dataset_ids": [uuid.uuid4().hex]}):
        assert triple(call(w.client, "POST", path, a_token, {}, body={"question": "alpha", **body})) == NOT_FOUND, "a token is pinned to its own workspace"
    # A's members: the team dataset is open to them, the owner's private dataset is not (D-27), and a mixed request is refused whole.
    for member in (w.normal, w.admin, w.victim):
        for ids in ([private], [team, private]):
            resp = call(w.client, "POST", path, member.token, {}, body={"dataset_ids": ids, "question": "alpha", **{"tenant_id": w.a.tenant_id}})
            assert triple(resp) == absent, f"a member of A with {len(ids)} id(s): {triple(resp)}"
    assert w.fake.requests == [], "a refused retrieval test reached the model provider"
    assert w.snapshot_chunks() == before, "a retrieval test changed A's chunks"


def check_chats_list(w: World) -> None:
    """GET /api/v1/chats: the list is the acting workspace's; a private assistant is its creator's alone, for A's owner-level members too."""
    before = w.snapshot_chats()
    smuggle = {"tenant_id": w.a.tenant_id, "user_id": w.a.user_id, "created_by": w.a.user_id}
    own_b = call(w.client, "GET", CHATS, w.b.token, {})
    assert own_b.status_code == 200 and own_b.json()["data"] == {"items": [], "total": 0}, own_b.text
    for who, label in ((w.b, "B"), (w.pending, "the pending invitee"), (w.spare, "a registered spare")):
        resp = call(w.client, "GET", CHATS, who.token, {}, query=smuggle)
        assert triple(resp) == NOT_FOUND, f"{label} naming tenant A's workspace must get the one not-found answer: {triple(resp)}"
        _assert_no_a_data(resp.text, w, f"the assistant list {label} asked for in A's name")
    assert call(w.client, "GET", CHATS, w.b.token, {}).text == own_b.text, "B's own list is unchanged by the smuggled requests"
    # A's members see the team assistant and never the owner's private one: there is no override for anyone.
    for member in (w.normal, w.admin, w.victim):
        resp = call(w.client, "GET", CHATS, member.token, {}, query={"tenant_id": w.a.tenant_id, "page_size": "100"})
        assert resp.status_code == 200, resp.text
        assert A_TEAM_CHAT in resp.text, "a member of A sees A's team assistant"
        assert A_PRIVATE_CHAT not in resp.text and str(w.a_private_chat["id"]) not in resp.text, "nobody but its creator sees a private assistant"
    token = str(w.a_tokens[0]["token"])
    as_token = call(w.client, "GET", CHATS, token, {})
    assert as_token.status_code == 200 and A_TEAM_CHAT in as_token.text, as_token.text
    assert triple(call(w.client, "GET", CHATS, token, {}, query={"tenant_id": w.b.tenant_id})) == NOT_FOUND, "a token is pinned to its own workspace"
    assert triple(call(w.client, "GET", CHATS, w.b_api_token, {}, query={"tenant_id": w.a.tenant_id})) == NOT_FOUND
    # A member cannot open the owner's private assistant by its real id either: the one 404 of an absent id.
    absent = triple(call(w.client, "GET", CHATS + "/{chat_id}", w.normal.token, {"chat_id": uuid.uuid4().hex}))
    assert absent == NOT_FOUND
    for who in (w.normal, w.admin):
        assert triple(call(w.client, "GET", CHATS + "/{chat_id}", who.token, {"chat_id": str(w.a_private_chat["id"])})) == absent
    assert w.snapshot_chats() == before


def check_chats_create(w: World) -> None:
    """POST /api/v1/chats: B creates nowhere near A, cannot adopt A's chat model or datasets, and nothing mass-assigns; A's assistants do not change."""
    before, snapshot = w.snapshot_chats(), w.snapshot()
    base = {"name": "matrix-intruder", "llm_id": a_chat_id()}
    for who, label in ((w.b, "B"), (w.pending, "the pending invitee"), (w.spare, "a registered spare")):
        resp = call(w.client, "POST", CHATS, who.token, {}, body={**base, "tenant_id": w.a.tenant_id})
        assert triple(resp) == NOT_FOUND, f"{label}: {triple(resp)}"
        _assert_no_a_data(resp.text, w, f"the refused creation of {label}")
    resp = call(w.client, "POST", CHATS, w.b.token, {}, body=base)
    _refused_as_unavailable(resp, "B uses A's chat model")
    _assert_no_a_data(resp.text, w, "the refusal of B's attempt to use A's chat model")
    adopt = call(w.client, "POST", CHATS, w.b.token, {}, body={**base, "kb_ids": [str(w.a_team_dataset["id"])]})
    assert adopt.status_code in (400, 404), f"B binds A's dataset: HTTP {adopt.status_code}"
    _assert_no_a_data(adopt.text, w, "the refusal of B's attempt to bind A's dataset")
    for field_name in ("created_by", "tenant_llm_id", "id", "dialog_id", "status", "source"):
        mass = call(w.client, "POST", CHATS, w.b.token, {}, body={**base, field_name: w.a.user_id})
        assert mass.status_code == 400, f"{field_name} cannot be assigned: HTTP {mass.status_code}"
    resp = call(w.client, "POST", CHATS, w.b_api_token, {}, body={**base, "tenant_id": w.a.tenant_id})
    assert triple(resp) == NOT_FOUND, f"B's API token is pinned to B's workspace: {triple(resp)}"
    # A's members cannot bind the owner's private dataset: the same not-found answer as an absent dataset.
    for member in (w.normal, w.admin):
        for ids in ([str(w.a_private_dataset["id"])], [uuid.uuid4().hex]):
            resp = call(w.client, "POST", CHATS, member.token, {}, body={**base, "kb_ids": ids, "tenant_id": w.a.tenant_id})
            assert resp.status_code == 404 and resp.json()["data"] == {"reason": "dataset_not_found"}, f"a member binding {len(ids)} unopenable dataset: {triple(resp)}"
    assert call(w.client, "GET", CHATS, w.b.token, {}).json()["data"] == {"items": [], "total": 0}, "none of B's refused requests stored an assistant"
    assert w.snapshot_chats() == before
    assert w.snapshot() == snapshot


def check_chat_completion(w: World) -> None:
    """The chat id lives in the JSON body, so swap it there and check that a refused turn stores nothing."""
    row = "POST /api/v1/chat/completions"
    body = {"chat_id": str(w.a_team_chat["id"]), "message": "hello", "stream": False}
    before = w.snapshot_chats()
    for who in (w.b, w.pending, w.spare):
        response = call(w.client, "POST", "/api/v1/chat/completions", who.token, {}, body=body)
        assert triple(response) == NOT_FOUND, f"{row}: {who.email} reached A's chat"
    absent = call(w.client, "POST", "/api/v1/chat/completions", w.a.token, {}, body={**body, "chat_id": uuid.uuid4().hex})
    assert triple(absent) == NOT_FOUND
    mismatch = call(w.client, "POST", "/api/v1/chat/completions", w.a.token, {}, body={**body, "tenant_id": w.b.tenant_id})
    assert triple(mismatch) == NOT_FOUND
    assert w.snapshot_chats() == before


def check_dataset_tags_aggregation(w: World) -> None:
    """Aggregation refuses a mixed private selection before returning any public subset."""
    before=w.snapshot()
    team=str(w.a_team_dataset["id"])
    private=str(w.a_private_dataset["id"])
    path=DATASETS+"/tags/aggregation"
    for token in (w.b.token,w.b_api_token,w.pending.token):
        response=call(w.client,"GET",path,token,{},query={"dataset_ids":team})
        assert triple(response)==NOT_FOUND
    mixed=call(w.client,"GET",path,w.normal.token,{},query={"dataset_ids":f"{team},{private}"})
    assert triple(mixed)==NOT_FOUND
    own=call(w.client,"GET",path,w.a.token,{},query={"dataset_ids":team})
    assert own.status_code==200 and own.json()["code"]==0
    assert w.snapshot()==before


def check_dataset_metadata_flattened(w: World) -> None:
    before = w.snapshot()
    team = str(w.a_team_dataset["id"])
    private = str(w.a_private_dataset["id"])
    path = DATASETS + "/metadata/flattened"
    for token in (w.b.token, w.b_api_token, w.pending.token):
        assert triple(call(w.client, "GET", path, token, {}, query={"dataset_ids": team})) == NOT_FOUND
    assert triple(call(w.client, "GET", path, w.normal.token, {}, query={"dataset_ids": f"{team},{private}"})) == NOT_FOUND
    own = call(w.client, "GET", path, w.a.token, {}, query={"dataset_ids": team})
    assert own.status_code == 200 and own.json()["code"] == 0
    assert w.snapshot() == before


NO_ID_CHECKS: dict[str, NoIdCheck] = {
    "GET /api/v1/datasets/metadata/flattened": check_dataset_metadata_flattened,
    "GET /api/v1/datasets/tags/aggregation": check_dataset_tags_aggregation,
    "POST /api/v1/chat/completions": check_chat_completion,
    "GET /api/v1/chats": check_chats_list,
    "POST /api/v1/chats": check_chats_create,
    "POST /api/v1/datasets/search": check_datasets_search,
    "DELETE /api/v1/datasets": check_datasets_delete,
    "POST /api/v1/documents/upload": check_documents_upload,
    "GET /api/v1/datasets": check_datasets_list,
    "POST /api/v1/datasets": check_datasets_create,
    "GET /api/v1/providers": check_providers_list,
    "PUT /api/v1/providers": check_providers_save,
    "GET /api/v1/models": check_models_list,
    "GET /api/v1/parser-backends": check_parser_backends,
    "GET /api/v1/models/default": check_models_default_get,
    "PATCH /api/v1/models/default": check_models_default_patch,
    "GET /api/v1/system/tokens": check_tokens_list,
    "POST /api/v1/system/tokens": check_tokens_create,
}


# --- the guard --------------------------------------------------------------------------------------------------


def coverage_problems(rows: Iterable[Row], builders: Mapping[str, Builder] = BUILDERS, no_id_checks: Mapping[str, NoIdCheck] = NO_ID_CHECKS) -> list[str]:
    """One message per registry row that no fixture covers, and per fixture entry that matches no row."""
    problems: list[str] = []
    keys: set[str] = set()
    for row in rows:
        keys.add(row.key)
        if row.params:
            if row.key not in builders:
                problems.append(f"{row.key}: scope tenant with path parameters {list(row.params)} has no fixture builder; add one to BUILDERS in test/testcases/_matrix_fixtures.py")
        elif row.key not in no_id_checks:
            problems.append(f"{row.key}: scope tenant with no path parameter has no isolation check; add one to NO_ID_CHECKS in test/testcases/_matrix_fixtures.py")
    for key in [*builders, *no_id_checks]:
        if key not in keys:
            problems.append(f"{key}: fixture entry matches no implemented scope-tenant row of conf/routes.yaml; fix or remove the key")
    return problems
