"""Response leak sweep (plan 02-25, SEC-01, T-02-120).

Every implemented endpoint of conf/routes.yaml is called through Nginx with real accounts, on its success path and on at least one
error path, and each real response (body and headers) is scanned by ``_leak_sweep``: no password field, no ``pbkdf2:`` hash, no
``access_token``, no OTP or reset ticket (except the verify response's own ticket), no internal column, no login token outside the
login row, and none of the *values* the run used or read back from the database. A registry row the sweep does not exercise fails the
test, like the cross-tenant matrix.
"""
from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
import yaml

from test.conftest import stack_env
from test.helpers.accounts import TEST_PASSWORD, Account, AccountRegistry, unique_email
from test.helpers.db import root_connection
from test.helpers.fake_provider import SECRET_ECHO_KEY, running_stack_fake_provider
from test.helpers.mail import delete_mail_for, extract_code, wait_for_mail
from test.helpers.uploads import pdf_bytes
from test.testcases._leak_sweep import CREDENTIAL_ROWS, ENVELOPE, KEY_SHAPE, LOGIN, TOKEN_ROWS, VERIFY, Secret, scan_response
from test.testcases._matrix_fixtures import (
    A_CHAT_MODEL,
    A_EMBED_MODEL,
    A_PROVIDER_KEY,
    B_PROVIDER_KEY,
    CHATS,
    COMPAT,
    DATASETS,
    MODELS,
    MODELS_DEFAULT,
    PROVIDER_SLUG,
    PROVIDERS,
    UPLOAD,
    World,
    a_chat_id,
    build_world,
)
from test.testcases._routes import ROUTES_FILE
from test.testcases.conftest import BASE_URL, compose

# The sentinel is shaped like a real OpenRouter key (the shape the log redactor and the scanner look for), assembled from parts so the
# secrets gate never sees one literal and it is never printed.
SENTINEL_PROVIDER_KEY = "-".join(("sk", "or", "v1", "FAKE" * 6))
LOG_WINDOW = 12  # the shortest fragment of the sentinel that must not appear in any log line
ROTATED_PROVIDER_KEY = "-".join(("leak", "sweep", "provider", "key", "0004"))
NEW_PASSWORD = "leak-sweep-new-pass-0007"
CHANGED_PASSWORD = "leak-sweep-changed-pass-0008"
TOKENS = "/api/v1/system/tokens"
USERS = "/api/v1/tenants/{tenant_id}/users"
# A distinctive question text: it is sent on every retrieval-test call and must not appear in any log line of the stack (plan 05-04, T-05-04-04).
SEARCH_QUESTION = "leaksweepquestion" + uuid.uuid4().hex[:12]
CHAT_QUESTION = "leaksweepchatquestion" + uuid.uuid4().hex[:12]


def implemented_rows(path: Path = ROUTES_FILE) -> list[str]:
    """``METHOD path`` of every implemented registry row, whatever its scope."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [f"{str(e['method']).upper()} {e['path']}" for e in data["endpoints"] if e.get("implemented") is True]


@dataclass
class Sweep:
    client: httpx.Client
    registry: AccountRegistry
    responses: list[tuple[str, str, httpx.Response]] = field(default_factory=list)
    secrets: list[Secret] = field(default_factory=list)
    started: str = field(default_factory=lambda: datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))  # the sweep's first request is not earlier
    envelopes: list[str] = field(default_factory=list)  # sealed key envelopes read from the database while the sweep ran

    def req(
        self, row: str, label: str, method: str, path: str, token: str | None = None, body: Any = None, *, files: Any = None, content: bytes | None = None, content_type: str | None = None
    ) -> httpx.Response:
        self.client.cookies.clear()  # only the bearer under test authenticates
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        if content_type:
            headers["Content-Type"] = content_type
        resp = self.client.request(method, path, headers=headers, json=body if files is None and content is None else None, files=files, content=content)
        self.responses.append((row, label, resp))
        return resp

    def secret(self, label: str, value: str, allowed: frozenset[str] = frozenset(), bounded: bool = False) -> None:
        if value:
            self.secrets.append(Secret(label, value, allowed, bounded))

    def account(self, prefix: str) -> Account:
        acc = self.registry.register(prefix=prefix)
        self.secret(f"session token of {prefix}", acc.token, frozenset({LOGIN}))
        return acc

    def errors(self, row: str, method: str, path: str, wrong_method: str = "PUT") -> None:
        """No credential, a made-up bearer value, and the wrong method."""
        self.req(row, "no credential", method, path)
        self.req(row, "made-up bearer", method, path, token="not-a-real-credential-" + uuid.uuid4().hex)
        self.req(row, "wrong method", wrong_method, path)


# --- exercisers: one group of rows each ---------------------------------------------------------------------------


def sweep_public_rows(s: Sweep) -> None:
    row = "GET /api/v1/pipelines"
    s.req(row, "success", "GET", "/api/v1/pipelines?type=builtin")
    s.req(row, "unknown type", "GET", "/api/v1/pipelines?type=private")
    s.req(row, "invalid credential ignored", "GET", "/api/v1/pipelines?type=builtin", token="catalog-invalid-credential")
    row = "GET /api/v1/pipelines/{id}"
    s.req(row, "success", "GET", "/api/v1/pipelines/one")
    s.req(row, "unknown id", "GET", "/api/v1/pipelines/unknown")
    for path in ("/health", "/api/v1/system/ping", "/api/v1/system/config", "/api/v1/language", "/api/v1/system/healthz", "/system/healthz"):
        s.req(f"GET {path}", "success", "GET", path)
        s.req(f"GET {path}", "wrong method", "POST", path)


def sweep_session_rows(s: Sweep, main: Account) -> None:
    for path in ("/api/v1/system/version", "/api/v1/system/status", "/system/status", "/v1/user/info", "/v1/user/tenant_info", "/v1/tenant/list"):
        row = f"GET {path}"
        s.req(row, "success", "GET", path, main.token)
        s.errors(row, "GET", path, "DELETE")
    api_token = s.req(f"POST {TOKENS}", "create for openapi", "POST", TOKENS, main.token).json()["data"]
    s.secret("api token of main", api_token["token"], TOKEN_ROWS)
    s.secret("beta value of main", api_token["beta"], TOKEN_ROWS)
    row = "GET /api/v1/openapi.json"
    s.req(row, "success with a session", "GET", "/api/v1/openapi.json", main.token)
    s.req(row, "success with an API token", "GET", "/api/v1/openapi.json", api_token["token"])
    s.errors(row, "GET", "/api/v1/openapi.json", "DELETE")
    row = "POST /v1/user/setting"
    s.req(row, "success", "POST", "/v1/user/setting", main.token, {"nickname": "leak-" + uuid.uuid4().hex[:8]})
    s.req(row, "invalid body", "POST", "/v1/user/setting", main.token, {"nickname": ""})
    s.req(row, "not an object", "POST", "/v1/user/setting", main.token, [1, 2])
    s.errors(row, "POST", "/v1/user/setting", "DELETE")


def sweep_account_rows(s: Sweep) -> None:
    email = unique_email("leakreg")
    row = "POST /api/v1/users"
    body = {"email": email, "password": TEST_PASSWORD, "nickname": "leak-reg"}
    resp = s.req(row, "success", "POST", "/api/v1/users", body=body)
    data = resp.json().get("data") or {}
    if data.get("id"):  # record the created rows for cleanup
        s.registry.created.append(Account(email, TEST_PASSWORD, "leak-reg", str(data["id"]), str(data.get("tenant_id") or data["id"]), ""))
    s.req(row, "duplicate email", "POST", "/api/v1/users", body=body)
    s.req(row, "invalid email", "POST", "/api/v1/users", body={**body, "email": "not-an-email"})
    s.req(row, "short password", "POST", "/api/v1/users", body={**body, "email": unique_email("leakreg"), "password": "short"})
    s.req(row, "wrong method", "GET", "/api/v1/users")

    login_acc = s.account("leakin")
    row = LOGIN
    ok = s.req(row, "success", "POST", "/api/v1/auth/login", body={"email": login_acc.email, "password": TEST_PASSWORD})
    s.secret("session token from a second login", str((ok.json().get("data") or {}).get("token", "")), frozenset({LOGIN}))
    s.req(row, "wrong password", "POST", "/api/v1/auth/login", body={"email": login_acc.email, "password": "wrong-" + TEST_PASSWORD})
    s.req(row, "unknown email", "POST", "/api/v1/auth/login", body={"email": unique_email("ghost"), "password": TEST_PASSWORD})
    s.req(row, "malformed", "POST", "/api/v1/auth/login", body={"email": 5})
    s.req(row, "wrong method", "GET", "/api/v1/auth/login")

    out = s.account("leakout")
    row = "POST /api/v1/auth/logout"
    s.req(row, "success", "POST", "/api/v1/auth/logout", out.token)
    s.req(row, "repeat with the ended session", "POST", "/api/v1/auth/logout", out.token)
    s.errors(row, "POST", "/api/v1/auth/logout", "GET")

    pw = s.account("leakpw")
    row = "POST /v1/user/setting/password"
    s.secret("changed password", CHANGED_PASSWORD)
    s.req(row, "wrong old password", "POST", "/v1/user/setting/password", pw.token, {"old_password": "wrong-" + TEST_PASSWORD, "new_password": CHANGED_PASSWORD})
    s.req(row, "weak new password", "POST", "/v1/user/setting/password", pw.token, {"old_password": TEST_PASSWORD, "new_password": "short"})
    s.req(row, "success", "POST", "/v1/user/setting/password", pw.token, {"old_password": TEST_PASSWORD, "new_password": CHANGED_PASSWORD})
    s.errors(row, "POST", "/v1/user/setting/password", "GET")


def sweep_password_reset_rows(s: Sweep) -> None:
    acc = s.account("leakrs")
    forgot, verify, reset = "/api/v1/auth/password/forgot/otp", "/api/v1/auth/password/forgot/otp/verify", "/api/v1/auth/password/reset"
    ghost = unique_email("leakghost")
    s.secret("new password of the reset flow", NEW_PASSWORD)
    try:
        s.req(f"POST {forgot}", "success", "POST", forgot, body={"email": acc.email})
        s.req(f"POST {forgot}", "unknown email", "POST", forgot, body={"email": ghost})
        s.req(f"POST {forgot}", "rate limited", "POST", forgot, body={"email": acc.email})
        s.req(f"POST {forgot}", "malformed", "POST", forgot, body={"email": 5})
        s.req(f"POST {forgot}", "wrong method", "GET", forgot)
        code = extract_code(wait_for_mail(acc.email))
        wrong = "000000" if code != "000000" else "000001"
        s.secret("the real one-time code", code, bounded=True)
        s.secret("a wrong one-time code", wrong, bounded=True)
        s.req(f"POST {verify}", "wrong code", "POST", verify, body={"email": acc.email, "otp": wrong})
        ok = s.req(f"POST {verify}", "success", "POST", verify, body={"email": acc.email, "otp": code})
        ticket = str((ok.json().get("data") or {}).get("reset_ticket", ""))
        s.secret("the reset ticket", ticket, frozenset({VERIFY}))
        s.req(f"POST {verify}", "malformed", "POST", verify, body={"email": acc.email})
        s.req(f"POST {verify}", "wrong method", "GET", verify)
        s.req(f"POST {reset}", "bad ticket", "POST", reset, body={"email": acc.email, "reset_ticket": "x" * 30, "new_password": NEW_PASSWORD})
        s.req(f"POST {reset}", "success", "POST", reset, body={"email": acc.email, "reset_ticket": ticket, "new_password": NEW_PASSWORD})
        s.req(f"POST {reset}", "replay", "POST", reset, body={"email": acc.email, "reset_ticket": ticket, "new_password": NEW_PASSWORD})
        s.req(f"POST {reset}", "wrong method", "GET", reset)
    finally:
        delete_mail_for(acc.email)


def sweep_tenant_rows(s: Sweep, w: World) -> None:
    a, b = w.a, w.b
    for tok in w.a_tokens:
        s.secret("API token of tenant A", str(tok["token"]), TOKEN_ROWS)
        s.secret("beta value of tenant A", str(tok["beta"]), TOKEN_ROWS)
    s.secret("API token of tenant B", w.b_api_token, TOKEN_ROWS)
    row = f"GET {TOKENS}"
    s.req(row, "success", "GET", TOKENS, a.token)
    s.req(row, "as an outsider", "GET", TOKENS, b.token)
    s.errors(row, "GET", TOKENS, "PUT")
    row = f"POST {TOKENS}"
    created = s.req(row, "success", "POST", TOKENS, a.token).json()["data"]
    s.secret("API token created in the sweep", str(created["token"]), TOKEN_ROWS)
    s.secret("beta value created in the sweep", str(created["beta"]), TOKEN_ROWS)
    s.req(row, "with an API token", "POST", TOKENS, w.b_api_token)
    s.errors(row, "POST", TOKENS, "PUT")
    row = f"DELETE {TOKENS}/{{token}}"
    s.req(row, "as an outsider", "DELETE", f"{TOKENS}/{w.a_tokens[1]['token']}", b.token)
    s.req(row, "nonexistent", "DELETE", f"{TOKENS}/ragflow-{uuid.uuid4().hex}", a.token)
    s.req(row, "success", "DELETE", f"{TOKENS}/{w.a_tokens[1]['token']}", a.token)
    s.errors(row, "DELETE", f"{TOKENS}/ragflow-{uuid.uuid4().hex}", "GET")

    users = USERS.format(tenant_id=a.tenant_id)
    row = f"GET {USERS}"
    s.req(row, "success as owner", "GET", users, a.token)
    s.req(row, "success as member", "GET", users, w.normal.token)
    s.req(row, "as an outsider", "GET", users, b.token)
    s.errors(row, "GET", users, "PUT")
    row = f"POST {USERS}"
    s.req(row, "success", "POST", users, a.token, {"email": w.spare.email})
    s.req(row, "already invited", "POST", users, a.token, {"email": w.spare.email})
    s.req(row, "unknown user", "POST", users, a.token, {"email": unique_email("nobody")})
    s.req(row, "invalid email", "POST", users, a.token, {"email": "nope"})
    s.req(row, "as an admin", "POST", users, w.admin.token, {"email": w.spare.email})
    s.req(row, "as an outsider", "POST", users, b.token, {"email": w.spare.email})
    s.errors(row, "POST", users, "PUT")
    row = "PATCH /api/v1/tenants/{tenant_id}"
    one = f"/api/v1/tenants/{a.tenant_id}"
    s.req(row, "invalid action", "PATCH", one, w.spare.token, {"action": "bogus"})
    s.req(row, "success (accept)", "PATCH", one, w.spare.token, {"action": "accept"})
    s.req(row, "repeat", "PATCH", one, w.spare.token, {"action": "accept"})
    s.req(row, "as an outsider", "PATCH", one, b.token, {"action": "accept"})
    s.errors(row, "PATCH", one, "PUT")
    row = "PATCH /api/v1/tenants/{tenant_id}/users/{user_id}"
    role = f"{users}/{w.normal.user_id}"
    s.req(row, "success", "PATCH", role, a.token, {"role": "admin"})
    s.req(row, "refused role", "PATCH", role, a.token, {"role": "owner"})
    s.req(row, "as an outsider", "PATCH", role, b.token, {"role": "admin"})
    s.req(row, "as an admin", "PATCH", f"{users}/{w.victim.user_id}", w.admin.token, {"role": "admin"})
    s.errors(row, "PATCH", role, "PUT")
    row = f"DELETE {USERS}"
    s.req(row, "as an admin", "DELETE", users, w.admin.token, {"user_id": w.victim.user_id})
    s.req(row, "as an outsider", "DELETE", users, b.token, {"user_id": w.victim.user_id})
    s.req(row, "success", "DELETE", users, a.token, {"user_id": w.victim.user_id})
    s.req(row, "repeat", "DELETE", users, a.token, {"user_id": w.victim.user_id})
    s.errors(row, "DELETE", users, "PUT")


def sweep_provider_rows(s: Sweep, w: World) -> None:
    """All six provider rows, each on a success and on an error path (plan 03-12). The sentinel key is sent in request bodies only."""
    assert w.fake is not None
    a, b, member = w.a, w.b, w.normal
    provider_keys = {
        "tenant A's provider key": A_PROVIDER_KEY,
        "tenant B's provider key": B_PROVIDER_KEY,
        "the sentinel provider key": SENTINEL_PROVIDER_KEY,
        "the rotated provider key": ROTATED_PROVIDER_KEY,
    }
    for label, key in provider_keys.items():
        s.secret(label, key, frozenset())  # no row may carry a key, including the PUT answer that received it
    chat = {"name": "leak-chat", "type": "chat"}
    scope = f"?tenant_id={a.tenant_id}"
    save = {"provider": COMPAT, "base_url": w.fake.stack_base_url, "models": [chat]}
    compat = f"{PROVIDERS}/{PROVIDER_SLUG}"

    row = f"GET {PROVIDERS}"
    s.req(row, "success as owner", "GET", PROVIDERS, a.token)
    s.req(row, "success as member", "GET", PROVIDERS + scope, member.token)
    s.req(row, "success with an API token", "GET", PROVIDERS, str(w.a_tokens[0]["token"]))
    s.req(row, "as an outsider", "GET", PROVIDERS + scope, b.token)
    s.errors(row, "GET", PROVIDERS, "DELETE")

    row = f"PUT {PROVIDERS}"
    s.req(row, "success (new key)", "PUT", PROVIDERS, a.token, {**save, "api_key": SENTINEL_PROVIDER_KEY})
    for envelope in sealed_envelopes(a.tenant_id):  # the stored form of the sentinel: neither it nor the key may reach a response or a log
        s.envelopes.append(envelope)
        s.secret("the sealed sentinel key envelope", envelope, frozenset())
    s.req(row, "success (rotation)", "PUT", PROVIDERS, a.token, {**save, "api_key": ROTATED_PROVIDER_KEY})
    s.req(row, "refused by the provider", "PUT", PROVIDERS, a.token, {**save, "api_key": SENTINEL_PROVIDER_KEY, "models": [{"name": "fake-401", "type": "chat"}]})
    s.req(row, "refused address", "PUT", PROVIDERS, a.token, {**save, "api_key": SENTINEL_PROVIDER_KEY, "base_url": "http://169.254.169.254/v1"})
    s.req(row, "unknown field", "PUT", PROVIDERS, a.token, {**save, "api_key": SENTINEL_PROVIDER_KEY, "created_by": a.user_id})
    s.req(row, "as a member", "PUT", PROVIDERS, member.token, {**save, "api_key": SENTINEL_PROVIDER_KEY, "tenant_id": a.tenant_id})
    s.req(row, "as an outsider", "PUT", PROVIDERS, b.token, {**save, "api_key": SENTINEL_PROVIDER_KEY, "tenant_id": a.tenant_id})
    s.req(row, "with an API token", "PUT", PROVIDERS, str(w.a_tokens[0]["token"]), {**save, "api_key": SENTINEL_PROVIDER_KEY})
    s.errors(row, "PUT", PROVIDERS, "PATCH")
    # The fake provider answers this model with an error that quotes a key. The echoed text is a secret too; the answer must not carry it.
    s.secret("a key quoted by the provider's error", SECRET_ECHO_KEY, frozenset())
    echo_owner = s.account("leakecho")  # its own workspace: the provider-test budget of A's is nearly spent
    echoed = s.req(row, "provider echoes a key", "PUT", PROVIDERS, echo_owner.token, {**save, "api_key": SENTINEL_PROVIDER_KEY, "models": [{"name": "fake-secret-echo", "type": "chat"}]})
    assert echoed.status_code >= 400, "the provider refused the key, so the save is refused"
    s.req(row, "second provider (Ollama)", "PUT", PROVIDERS, a.token, {"provider": "Ollama", "base_url": w.fake.stack_ollama_url, "models": [chat]})

    row = f"GET {PROVIDERS}/{{provider}}/models"
    s.req(row, "success as owner", "GET", f"{compat}/models", a.token)
    s.req(row, "success as member", "GET", f"{compat}/models{scope}", member.token)
    s.req(row, "unknown provider", "GET", f"{PROVIDERS}/{uuid.uuid4().hex}/models", a.token)
    s.req(row, "as an outsider", "GET", f"{compat}/models{scope}", b.token)
    s.errors(row, "GET", f"{compat}/models", "DELETE")

    row = f"GET {PROVIDERS}/{{provider}}/instances/{{instance}}"
    s.req(row, "success", "GET", f"{compat}/instances/default", a.token)
    s.req(row, "nonexistent instance", "GET", f"{compat}/instances/{uuid.uuid4().hex[:12]}", a.token)
    s.req(row, "as a member", "GET", f"{compat}/instances/default{scope}", member.token)
    s.req(row, "as an outsider", "GET", f"{compat}/instances/default{scope}", b.token)
    s.req(row, "with an API token", "GET", f"{compat}/instances/default", str(w.a_tokens[0]["token"]))
    s.errors(row, "GET", f"{compat}/instances/default", "DELETE")

    row = f"POST {PROVIDERS}/{{provider}}/instances"
    added = {"models": [{"name": "leak-chat-2", "type": "chat"}]}
    s.req(row, "success (models only)", "POST", f"{compat}/instances", a.token, added)
    s.req(row, "duplicate model", "POST", f"{compat}/instances", a.token, added)
    s.req(row, "unconfigured provider", "POST", f"{PROVIDERS}/openai/instances", a.token, added)
    s.req(row, "invalid body", "POST", f"{compat}/instances", a.token, {"models": []})
    s.req(row, "as a member", "POST", f"{compat}/instances", member.token, {**added, "tenant_id": a.tenant_id})
    s.req(row, "as an outsider", "POST", f"{compat}/instances", b.token, {**added, "tenant_id": a.tenant_id})
    s.req(row, "with an API token", "POST", f"{compat}/instances", str(w.a_tokens[0]["token"]), added)
    s.errors(row, "POST", f"{compat}/instances", "GET")

    row = f"DELETE {PROVIDERS}/{{provider}}"
    ollama = f"{PROVIDERS}/ollama"
    s.req(row, "as a member", "DELETE", ollama + scope, member.token)
    s.req(row, "as an outsider", "DELETE", ollama + scope, b.token)
    s.req(row, "with an API token", "DELETE", ollama, str(w.a_tokens[0]["token"]))
    s.req(row, "success", "DELETE", ollama, a.token)
    s.req(row, "repeat", "DELETE", ollama, a.token)
    s.errors(row, "DELETE", ollama, "GET")


def sweep_model_rows(s: Sweep, w: World) -> None:
    """The three model rows, each on a success and on error paths (plan 03-13). Runs after the provider rows, which leave ``leak-chat`` configured."""
    a, b, member = w.a, w.b, w.normal
    token = str(w.a_tokens[0]["token"])
    scope = f"?tenant_id={a.tenant_id}"
    chat_id = f"leak-chat@{COMPAT}"

    row = f"GET {MODELS}"
    s.req(row, "success as owner", "GET", MODELS, a.token)
    s.req(row, "filtered by type", "GET", MODELS + "?type=embedding", a.token)
    s.req(row, "success as member", "GET", MODELS + scope, member.token)
    s.req(row, "success with an API token", "GET", MODELS, token)
    s.req(row, "invalid type", "GET", MODELS + "?type=image", a.token)
    s.req(row, "as an outsider", "GET", MODELS + scope, b.token)
    s.errors(row, "GET", MODELS, "DELETE")

    row = f"GET {MODELS_DEFAULT}"
    s.req(row, "success as owner", "GET", MODELS_DEFAULT, a.token)
    s.req(row, "success as member", "GET", MODELS_DEFAULT + scope, member.token)
    s.req(row, "success with an API token", "GET", MODELS_DEFAULT, token)
    s.req(row, "as an outsider", "GET", MODELS_DEFAULT + scope, b.token)
    s.errors(row, "GET", MODELS_DEFAULT, "DELETE")

    row = f"PATCH {MODELS_DEFAULT}"
    s.req(row, "success (choose)", "PATCH", MODELS_DEFAULT, a.token, {"chat": chat_id})
    s.req(row, "success (clear)", "PATCH", MODELS_DEFAULT, a.token, {"chat": None})
    s.req(row, "unknown model", "PATCH", MODELS_DEFAULT, a.token, {"chat": f"no-such-model@{COMPAT}"})
    s.req(row, "over-long id", "PATCH", MODELS_DEFAULT, a.token, {"embedding": "x" * 129 + f"@{COMPAT}"})
    s.req(row, "empty body", "PATCH", MODELS_DEFAULT, a.token, {})
    s.req(row, "unknown field", "PATCH", MODELS_DEFAULT, a.token, {"chat": None, "created_by": a.user_id})
    s.req(row, "as a member", "PATCH", MODELS_DEFAULT, member.token, {"chat": None, "tenant_id": a.tenant_id})
    s.req(row, "as an outsider", "PATCH", MODELS_DEFAULT, b.token, {"chat": None, "tenant_id": a.tenant_id})
    s.req(row, "with an API token", "PATCH", MODELS_DEFAULT, token, {"chat": None})
    s.errors(row, "PATCH", MODELS_DEFAULT, "PUT")


def sweep_dataset_rows(s: Sweep, w: World) -> None:
    """The three dataset rows, each on a success and on error paths (plan 03-14). A's embedding default exists since the world was built."""
    a, b, member = w.a, w.b, w.normal
    token = str(w.a_tokens[0]["token"])
    scope = f"?tenant_id={a.tenant_id}"
    name = "leak-dataset-" + uuid.uuid4().hex[:8]

    row = f"POST {DATASETS}"
    made = s.req(row, "success (team)", "POST", DATASETS, a.token, {"name": name, "permission": "team", "description": "leak sweep"})
    s.req(row, "success (explicit model)", "POST", DATASETS, a.token, {"name": name + "-b", "embd_id": f"{A_EMBED_MODEL}@{COMPAT}"})
    s.req(row, "duplicate name", "POST", DATASETS, a.token, {"name": name.upper()})
    s.req(row, "unknown embedding model", "POST", DATASETS, a.token, {"name": name + "-c", "embd_id": f"no-such-model@{COMPAT}"})
    s.req(row, "over-long model id", "POST", DATASETS, a.token, {"name": name + "-d", "embd_id": "x" * 129 + f"@{COMPAT}"})
    s.req(row, "invalid name", "POST", DATASETS, a.token, {"name": ""})
    s.req(row, "invalid parser", "POST", DATASETS, a.token, {"name": name + "-e", "parser_id": "bogus"})
    s.req(row, "unknown field", "POST", DATASETS, a.token, {"name": name + "-f", "created_by": a.user_id})
    s.req(row, "no default embedding", "POST", DATASETS, b.token, {"name": name + "-g"})
    s.req(row, "as an outsider", "POST", DATASETS, b.token, {"name": name + "-h", "tenant_id": a.tenant_id})
    s.req(row, "with an API token", "POST", DATASETS, token, {"name": name + "-i"})
    s.errors(row, "POST", DATASETS, "PATCH")
    dataset_id = str((made.json().get("data") or {}).get("id", ""))

    row = f"GET {DATASETS}"
    s.req(row, "success as owner", "GET", DATASETS, a.token)
    s.req(row, "success with keywords and paging", "GET", DATASETS + "?keywords=leak&page=1&page_size=2", a.token)
    s.req(row, "success as member", "GET", DATASETS + scope, member.token)
    s.req(row, "success with an API token", "GET", DATASETS, token)
    s.req(row, "invalid page size", "GET", DATASETS + "?page_size=101", a.token)
    s.req(row, "as an outsider", "GET", DATASETS + scope, b.token)
    s.errors(row, "GET", DATASETS, "PATCH")

    row = f"GET {DATASETS}/{{dataset_id}}"
    detail = f"{DATASETS}/{dataset_id}"
    s.req(row, "success as owner", "GET", detail, a.token)
    s.req(row, "success as member (team)", "GET", detail, member.token)
    s.req(row, "success with an API token", "GET", detail, token)
    s.req(row, "private dataset as a member", "GET", f"{DATASETS}/{w.a_private_dataset['id']}", member.token)
    s.req(row, "absent id", "GET", f"{DATASETS}/{uuid.uuid4().hex}", a.token)
    s.req(row, "malformed id", "GET", f"{DATASETS}/not-an-id", a.token)
    s.req(row, "as an outsider", "GET", detail, b.token)
    s.errors(row, "GET", detail, "PATCH")


def sweep_upload_rows(s: Sweep, w: World) -> None:
    """``POST /api/v1/documents/upload`` on success and error paths (plan 03-16). Uploads land in A's team dataset; the registry removes them with A's workspace."""
    a, b, member = w.a, w.b, w.normal
    token = str(w.a_tokens[0]["token"])
    row = f"POST {UPLOAD}"
    team = f"{UPLOAD}?dataset_id={w.a_team_dataset['id']}"
    private = f"{UPLOAD}?dataset_id={w.a_private_dataset['id']}"

    def pdf(name: str) -> list[tuple[str, tuple[str, bytes, str]]]:
        return [("file", (name, pdf_bytes("leak"), "application/pdf"))]

    s.req(row, "success as owner", "POST", team, a.token, files=pdf("leak-one.pdf"))
    s.req(row, "success as member (team)", "POST", team, member.token, files=pdf("leak-two.pdf"))
    s.req(row, "success with an API token", "POST", team, token, files=pdf("leak-three.pdf"))
    s.req(row, "success with a parser override", "POST", team + "&parser_id=book", a.token, files=pdf("leak-four.pdf"))
    s.req(row, "bad extension", "POST", team, a.token, files=[("file", ("leak.exe", b"MZ\x90\x00", "application/octet-stream"))])
    s.req(row, "wrong magic bytes", "POST", team, a.token, files=[("file", ("leak.pdf", b"not a pdf", "application/pdf"))])
    s.req(row, "traversal name", "POST", team, a.token, files=pdf("../../etc/passwd.pdf"))
    s.req(row, "invalid parser", "POST", team + "&parser_id=bogus", a.token, files=pdf("leak-five.pdf"))
    s.req(row, "no files", "POST", team, a.token, content=b"{}", content_type="application/json")
    s.req(row, "private dataset as a member", "POST", private, member.token, files=pdf("leak-six.pdf"))
    s.req(row, "absent dataset", "POST", f"{UPLOAD}?dataset_id={uuid.uuid4().hex}", a.token, files=pdf("leak-seven.pdf"))
    s.req(row, "malformed dataset id", "POST", f"{UPLOAD}?dataset_id=not-an-id", a.token, files=pdf("leak-eight.pdf"))
    s.req(row, "no dataset id", "POST", UPLOAD, a.token, files=pdf("leak-nine.pdf"))
    s.req(row, "as an outsider", "POST", team, b.token, files=pdf("leak-ten.pdf"))
    s.errors(row, "POST", team, "PATCH")


def sweep_document_rows(s: Sweep, w: World) -> None:
    """``GET`` and ``DELETE`` on ``/api/v1/datasets/{dataset_id}/documents``, each on success and error paths (plan 03-17).

    Documents to delete are uploaded through the real route first (their responses are scanned under the upload row). The registry removes whatever is left
    with A's workspace.
    """
    a, b, member = w.a, w.b, w.normal
    token = str(w.a_tokens[0]["token"])
    team = f"{DATASETS}/{w.a_team_dataset['id']}/documents"
    private = f"{DATASETS}/{w.a_private_dataset['id']}/documents"
    upload_row = f"POST {UPLOAD}"

    def uploaded(who_token: str, name: str) -> str:
        files = [("file", (name, pdf_bytes("leak-doc"), "application/pdf"))]
        resp = s.req(upload_row, "document for the delete sweep", "POST", f"{UPLOAD}?dataset_id={w.a_team_dataset['id']}", who_token, files=files)
        return str(resp.json()["data"][0]["id"])

    row = f"GET {DATASETS}/{{dataset_id}}/documents"
    s.req(row, "success as owner", "GET", team, a.token)
    s.req(row, "success with keywords and paging", "GET", team + "?keywords=matrix&page=1&page_size=1", a.token)
    s.req(row, "success as member (team)", "GET", team, member.token)
    s.req(row, "success with an API token", "GET", team, token)
    s.req(row, "own private dataset", "GET", private, a.token)
    s.req(row, "invalid page size", "GET", team + "?page_size=101", a.token)
    s.req(row, "invalid page", "GET", team + "?page=0", a.token)
    s.req(row, "private dataset as a member", "GET", private, member.token)
    s.req(row, "absent dataset", "GET", f"{DATASETS}/{uuid.uuid4().hex}/documents", a.token)
    s.req(row, "malformed dataset id", "GET", f"{DATASETS}/not-an-id/documents", a.token)
    s.req(row, "as an outsider", "GET", team, b.token)
    s.errors(row, "GET", team, "PATCH")

    row = f"DELETE {DATASETS}/{{dataset_id}}/documents"
    first, second = uploaded(a.token, "leak-del-one.pdf"), uploaded(a.token, "leak-del-two.pdf")
    s.req(row, "success as owner", "DELETE", team, a.token, {"ids": [first]})
    s.req(row, "repeated delete", "DELETE", team, a.token, {"ids": [first]})
    s.req(row, "success as the uploading member", "DELETE", team, member.token, {"ids": [uploaded(member.token, "leak-del-member.pdf")]})
    s.req(row, "another member's document", "DELETE", team, member.token, {"ids": [second]})
    s.req(row, "success with an API token", "DELETE", team, token, {"ids": [uploaded(token, "leak-del-token.pdf")]})
    s.req(row, "ids that are not ids", "DELETE", team, a.token, {"ids": ["not-hex"]})
    s.req(row, "empty ids", "DELETE", team, a.token, {"ids": []})
    s.req(row, "unknown field", "DELETE", team, a.token, {"ids": [second], "tenant_id": a.tenant_id})
    s.req(row, "unknown document", "DELETE", team, a.token, {"ids": [uuid.uuid4().hex]})
    s.req(row, "private dataset as a member", "DELETE", private, member.token, {"ids": [str(w.a_private_documents[0]["id"])]})
    s.req(row, "absent dataset", "DELETE", f"{DATASETS}/{uuid.uuid4().hex}/documents", a.token, {"ids": [second]})
    s.req(row, "malformed dataset id", "DELETE", f"{DATASETS}/not-an-id/documents", a.token, {"ids": [second]})
    s.req(row, "as an outsider", "DELETE", team, b.token, {"ids": [second]})
    s.errors(row, "DELETE", team, "PATCH")


def sweep_dataset_write_rows(s: Sweep, w: World) -> None:
    """``PUT /api/v1/datasets/{dataset_id}`` and ``DELETE /api/v1/datasets`` on success and error paths (plan 03-18).

    The datasets they change are made here through the real create route (scanned under the create row), so the world's own datasets stay for the checks that
    run after the sweep. Deleting runs last for the same reason.
    """
    a, b, member = w.a, w.b, w.normal
    token = str(w.a_tokens[0]["token"])
    create_row = f"POST {DATASETS}"
    suffix = uuid.uuid4().hex[:8]

    def make(label: str, **extra: Any) -> str:
        resp = s.req(create_row, f"dataset for the {label} sweep", "POST", DATASETS, a.token, {"name": f"leak-w-{label}-{suffix}", "permission": "team", **extra})
        return str(resp.json()["data"]["id"])

    first, second, third, fourth, fifth = make("first"), make("second"), make("third"), make("fourth"), make("fifth")

    row = f"PUT {DATASETS}/{{dataset_id}}"
    path = f"{DATASETS}/{first}"
    s.req(row, "success (description and permission)", "PUT", path, a.token, {"description": "leak sweep", "permission": "team"})
    s.req(row, "success (rename)", "PUT", path, a.token, {"name": f"leak-w-renamed-{suffix}"})
    s.req(row, "success (same embedding model)", "PUT", path, a.token, {"embd_id": f"{A_EMBED_MODEL}@{COMPAT}"})
    s.req(row, "success (parser configuration)", "PUT", path, a.token, {"parser_config": {"chunk_token_num": 256}})
    s.req(row, "success with an API token", "PUT", path, token, {"description": "by token"})
    s.req(row, "duplicate name", "PUT", path, a.token, {"name": f"leak-w-second-{suffix}".upper()})
    s.req(row, "unknown embedding model", "PUT", path, a.token, {"embd_id": f"no-such-model@{COMPAT}"})
    s.req(row, "chat model as embedding model", "PUT", path, a.token, {"embd_id": f"{A_CHAT_MODEL}@{COMPAT}"})
    s.req(row, "invalid parser", "PUT", path, a.token, {"parser_id": "bogus"})
    s.req(row, "null name", "PUT", path, a.token, {"name": None})
    s.req(row, "no changes", "PUT", path, a.token, {})
    s.req(row, "unknown field", "PUT", path, a.token, {"description": "x", "created_by": a.user_id})
    s.req(row, "plain member of a team dataset", "PUT", path, member.token, {"description": "member"})
    s.req(row, "private dataset as a member", "PUT", f"{DATASETS}/{w.a_private_dataset['id']}", member.token, {"description": "member"})
    s.req(row, "absent id", "PUT", f"{DATASETS}/{uuid.uuid4().hex}", a.token, {"description": "x"})
    s.req(row, "malformed id", "PUT", f"{DATASETS}/not-an-id", a.token, {"description": "x"})
    s.req(row, "as an outsider", "PUT", path, b.token, {"description": "outsider"})
    s.errors(row, "PUT", path, "PATCH")

    row = f"DELETE {DATASETS}"
    s.req(row, "success as owner", "DELETE", DATASETS, a.token, {"ids": [third]})
    s.req(row, "repeated delete", "DELETE", DATASETS, a.token, {"ids": [third]})
    s.req(row, "success with an API token", "DELETE", DATASETS, token, {"ids": [fourth], "tenant_id": a.tenant_id})
    s.req(row, "plain member of a team dataset", "DELETE", DATASETS, member.token, {"ids": [first], "tenant_id": a.tenant_id})
    s.req(row, "private dataset as a member", "DELETE", DATASETS, member.token, {"ids": [str(w.a_private_dataset["id"])], "tenant_id": a.tenant_id})
    s.req(row, "ids that are not ids", "DELETE", DATASETS, a.token, {"ids": ["not-hex"]})
    s.req(row, "empty ids", "DELETE", DATASETS, a.token, {"ids": []})
    s.req(row, "unknown field", "DELETE", DATASETS, a.token, {"ids": [first], "created_by": a.user_id})
    s.req(row, "unknown dataset", "DELETE", DATASETS, a.token, {"ids": [uuid.uuid4().hex]})
    s.req(row, "one unknown id with a real one", "DELETE", DATASETS, a.token, {"ids": [first, uuid.uuid4().hex]})
    s.req(row, "as an outsider", "DELETE", DATASETS, b.token, {"ids": [first]})
    s.req(row, "as an outsider naming the workspace", "DELETE", DATASETS, b.token, {"ids": [first], "tenant_id": a.tenant_id})
    s.errors(row, "DELETE", DATASETS, "PATCH")
    s.req(row, "success with several ids", "DELETE", DATASETS, a.token, {"ids": [first, second, fifth], "tenant_id": a.tenant_id})


def sweep_dataset_tag_rows(s: Sweep, w: World) -> None:
    """Exercise authorized tag reads, selected deletion and mixed private refusal."""
    team=f"{DATASETS}/{w.a_team_dataset['id']}/tags"
    private=f"{DATASETS}/{w.a_private_dataset['id']}/tags"
    owner=w.a.token
    member=w.normal.token
    row=f"GET {DATASETS}/{{dataset_id}}/tags"
    s.req(row,"team tags","GET",team,owner)
    s.req(row,"private tags as member","GET",private,member)
    row=f"DELETE {DATASETS}/{{dataset_id}}/tags"
    s.req(row,"selected tags","DELETE",team,owner,{"tags":["unused-leak-sweep-tag"]})
    s.req(row,"private tags as member","DELETE",private,member,{"tags":["unused-leak-sweep-tag"]})
    row=f"GET {DATASETS}/tags/aggregation"
    s.req(row,"selected team","GET",f"{DATASETS}/tags/aggregation?dataset_ids={w.a_team_dataset['id']}",owner)
    s.req(row,"mixed private as member","GET",f"{DATASETS}/tags/aggregation?dataset_ids={w.a_team_dataset['id']},{w.a_private_dataset['id']}",member)


def sweep_document_metadata_rows(s: Sweep, w: World) -> None:
    team_id = w.a_team_dataset["id"]
    private_id = w.a_private_dataset["id"]
    team = f"{DATASETS}/{team_id}"
    private = f"{DATASETS}/{private_id}"
    owner, member = w.a.token, w.normal.token
    row = f"GET {DATASETS}/metadata/flattened"
    s.req(row, "authorized metadata", "GET", f"{DATASETS}/metadata/flattened?dataset_ids={team_id}", owner)
    s.req(row, "mixed private metadata", "GET", f"{DATASETS}/metadata/flattened?dataset_ids={team_id},{private_id}", member)
    row = f"GET {DATASETS}/{{dataset_id}}/metadata/config"
    s.req(row, "authorized metadata config", "GET", f"{team}/metadata/config", owner)
    s.req(row, "private metadata config", "GET", f"{private}/metadata/config", member)
    row = f"PATCH {DATASETS}/{{dataset_id}}/documents/metadatas"
    body = {"document_ids": [w.a_team_documents[0]["id"]], "metadata": {"sweep_note": "safe"}, "mode": "merge"}
    s.req(row, "selected metadata", "PATCH", f"{team}/documents/metadatas", owner, body)
    s.req(row, "private metadata", "PATCH", f"{private}/documents/metadatas", member, body)


def sweep_dataset_job_rows(s: Sweep, w: World) -> None:
    """Exercise actual job start and scoped reads/cancel without exposing sentinel task ids."""
    from test.helpers.wait import wait_until

    owner, member = w.a.token, w.normal.token
    made = s.req(f"POST {DATASETS}", "dataset for job sweep", "POST", DATASETS, owner,
                 {"name": "leak-job-" + uuid.uuid4().hex[:8]})
    team_id = str(made.json()["data"]["id"])
    file = s.req(f"POST {UPLOAD}", "source for job sweep", "POST", f"{UPLOAD}?dataset_id={team_id}", owner,
                 files=[("file", ("job-source.txt", b"Lighthouse height is 52 metres. Calibration offset is 73 units.", "text/plain"))])
    doc_id = str(file.json()["data"][0]["id"])
    s.req(f"POST {DATASETS}/{{dataset_id}}/documents/parse", "parse source for job sweep", "POST",
          f"{DATASETS}/{team_id}/documents/parse", owner, {"doc_ids": [doc_id], "run": "1"})
    wait_until(lambda: s.client.get(f"{DATASETS}/{team_id}/documents/{doc_id}", headers={"Authorization": f"Bearer {owner}"}).json().get("data", {}).get("run") == "3", timeout=90)
    s.req(f"PUT {DATASETS}/{{dataset_id}}", "job config", "PUT", f"{DATASETS}/{team_id}", owner,
          {"parser_config": {"auto_keywords": 1}})
    team = f"{DATASETS}/{team_id}/jobs"
    private = f"{DATASETS}/{w.a_private_dataset['id']}/jobs"
    row = f"POST {DATASETS}/{{dataset_id}}/jobs"
    started = s.req(row, "owned start", "POST", team, owner, {"type": "enrich"})
    job_id = str(started.json()["data"]["id"])
    s.req(row, "foreign start", "POST", private, member, {"type": "enrich"})
    s.req(row, "invalid type", "POST", team, owner, {"type": "unknown"})
    s.errors(row, "POST", team, "DELETE")
    row = f"GET {DATASETS}/{{dataset_id}}/jobs"
    s.req(row, "owned list", "GET", team, owner)
    s.req(row, "private list as member", "GET", private, member)
    s.errors(row, "GET", team, "DELETE")
    row = f"GET {DATASETS}/{{dataset_id}}/jobs/{{job_id}}"
    s.req(row, "owned status", "GET", f"{team}/{job_id}", owner)
    s.req(row, "foreign status", "GET", f"{private}/{job_id}", member)
    s.errors(row, "GET", f"{team}/{job_id}", "DELETE")
    row = f"POST {DATASETS}/{{dataset_id}}/jobs/{{job_id}}/cancel"
    s.req(row, "owned cancel", "POST", f"{team}/{job_id}/cancel", owner)
    s.req(row, "foreign cancel", "POST", f"{private}/{job_id}/cancel", member)
    s.errors(row, "POST", f"{team}/{job_id}/cancel", "DELETE")
    s.req(f"DELETE {DATASETS}", "job sweep cleanup", "DELETE", DATASETS, owner, {"ids": [team_id]})


def sweep_parse_rows(s: Sweep, w: World) -> None:
    """``POST /api/v1/datasets/{dataset_id}/documents/parse`` on success and error paths (plan 04-14).

    Text documents are uploaded through the real route (scanned under the upload row). Every one that was started is cancelled again so the executor
    does not keep working, and removed at the end through the delete row.
    """
    a, b, member = w.a, w.b, w.normal
    token = str(w.a_tokens[0]["token"])
    team_id = str(w.a_team_dataset["id"])
    team = f"{DATASETS}/{team_id}/documents/parse"
    private = f"{DATASETS}/{w.a_private_dataset['id']}/documents/parse"
    upload_row = f"POST {UPLOAD}"
    delete_row = f"DELETE {DATASETS}/{{dataset_id}}/documents"
    made: list[str] = []

    def uploaded(who_token: str, name: str) -> str:
        files = [("file", (name, ("leak parse text. " * 40).encode(), "text/plain"))]
        resp = s.req(upload_row, "document for the parse sweep", "POST", f"{UPLOAD}?dataset_id={team_id}", who_token, files=files)
        doc_id = str(resp.json()["data"][0]["id"])
        made.append(doc_id)
        return doc_id

    row = f"POST {DATASETS}/{{dataset_id}}/documents/parse"
    first, second, third = uploaded(a.token, "leak-parse-one.txt"), uploaded(member.token, "leak-parse-member.txt"), uploaded(a.token, "leak-parse-token.txt")
    s.req(row, "success as owner", "POST", team, a.token, {"doc_ids": [first], "run": "1"})
    s.req(row, "started again at once", "POST", team, a.token, {"doc_ids": [first], "run": "1"})
    s.req(row, "confirmation needed or already running", "POST", team, a.token, {"doc_ids": [first], "run": "1", "confirm_replace": False})
    s.req(row, "cancel as owner", "POST", team, a.token, {"doc_ids": [first], "run": "2"})
    s.req(row, "success as the uploading member", "POST", team, member.token, {"doc_ids": [second], "run": "1"})
    s.req(row, "cancel as the uploading member", "POST", team, member.token, {"doc_ids": [second], "run": "2"})
    s.req(row, "success with an API token", "POST", team, token, {"doc_ids": [third], "run": "1"})
    s.req(row, "cancel with an API token", "POST", team, token, {"doc_ids": [third], "run": "2"})
    s.req(row, "another member's document", "POST", team, member.token, {"doc_ids": [first], "run": "1"})
    s.req(row, "ids that are not ids", "POST", team, a.token, {"doc_ids": ["not-hex"], "run": "1"})
    s.req(row, "empty ids", "POST", team, a.token, {"doc_ids": [], "run": "1"})
    s.req(row, "unknown run value", "POST", team, a.token, {"doc_ids": [first], "run": "9"})
    s.req(row, "unknown field", "POST", team, a.token, {"doc_ids": [first], "run": "1", "priority": 1})
    s.req(row, "unknown document", "POST", team, a.token, {"doc_ids": [uuid.uuid4().hex], "run": "1"})
    s.req(row, "private dataset as a member", "POST", private, member.token, {"doc_ids": [str(w.a_private_documents[0]["id"])], "run": "1"})
    s.req(row, "absent dataset", "POST", f"{DATASETS}/{uuid.uuid4().hex}/documents/parse", a.token, {"doc_ids": [first], "run": "1"})
    s.req(row, "malformed dataset id", "POST", f"{DATASETS}/not-an-id/documents/parse", a.token, {"doc_ids": [first], "run": "1"})
    s.req(row, "as an outsider", "POST", team, b.token, {"doc_ids": [first], "run": "1"})
    s.errors(row, "POST", team, "PATCH")
    s.req(delete_row, "cleanup of the parse sweep documents", "DELETE", f"{DATASETS}/{team_id}/documents", a.token, {"ids": made})


def sweep_detail_rows(s: Sweep, w: World) -> None:
    """``GET`` and ``PATCH`` on ``/api/v1/datasets/{dataset_id}/documents/{doc_id}`` on success and error paths (plan 04-16).

    The member's own document (uploaded through the real route, scanned under the upload row) is the one the member may change; A's documents are
    the ones the member may only read.
    """
    a, b, member = w.a, w.b, w.normal
    token = str(w.a_tokens[0]["token"])
    team_id = str(w.a_team_dataset["id"])
    private_id = str(w.a_private_dataset["id"])
    base = f"{DATASETS}/{team_id}/documents"
    theirs = f"{base}/{w.a_team_documents[0]['id']}"
    private = f"{DATASETS}/{private_id}/documents/{w.a_private_documents[0]['id']}"
    files = [("file", ("leak-detail-member.txt", ("leak detail text. " * 40).encode(), "text/plain"))]
    made = s.req(f"POST {UPLOAD}", "document for the detail sweep", "POST", f"{UPLOAD}?dataset_id={team_id}", member.token, files=files)
    mine = f"{base}/{made.json()['data'][0]['id']}"
    absent = f"{base}/{uuid.uuid4().hex}"
    change = {"parser_config": {"chunk_token_num": 256}}

    row = f"GET {DATASETS}/{{dataset_id}}/documents/{{doc_id}}"
    s.req(row, "success as owner", "GET", theirs, a.token)
    s.req(row, "success as member (team)", "GET", theirs, member.token)
    s.req(row, "success with an API token", "GET", theirs, token)
    s.req(row, "own private dataset", "GET", private, a.token)
    s.req(row, "private dataset as a member", "GET", private, member.token)
    s.req(row, "absent document", "GET", absent, a.token)
    s.req(row, "malformed document id", "GET", f"{base}/not-an-id", a.token)
    s.req(row, "absent dataset", "GET", f"{DATASETS}/{uuid.uuid4().hex}/documents/{uuid.uuid4().hex}", a.token)
    s.req(row, "malformed dataset id", "GET", f"{DATASETS}/not-an-id/documents/{uuid.uuid4().hex}", a.token)
    s.req(row, "as an outsider", "GET", theirs, b.token)
    s.errors(row, "GET", theirs, "PUT")

    row = f"PATCH {DATASETS}/{{dataset_id}}/documents/{{doc_id}}"
    s.req(row, "success as the uploading member", "PATCH", mine, member.token, change)
    s.req(row, "success as owner", "PATCH", theirs, a.token, {"parser_config": {"delimiter": "##", "overlapped_percent": 5}})
    s.req(row, "success with an API token", "PATCH", theirs, token, change)
    s.req(row, "another member's document", "PATCH", theirs, member.token, change)
    s.req(row, "method not built", "PATCH", theirs, a.token, {"parser_id": "qa"})
    s.req(row, "bad value", "PATCH", theirs, a.token, {"parser_config": {"chunk_token_num": 0}})
    s.req(row, "unknown field", "PATCH", theirs, a.token, {"run": "1"})
    s.req(row, "unknown setting", "PATCH", theirs, a.token, {"parser_config": {"pages": [[1, 2]]}})
    s.req(row, "unknown parser", "PATCH", theirs, a.token, {"parser_id": "bogus"})
    s.req(row, "absent document", "PATCH", absent, a.token, change)
    s.req(row, "malformed document id", "PATCH", f"{base}/not-an-id", a.token, change)
    s.req(row, "private dataset as a member", "PATCH", private, member.token, change)
    s.req(row, "absent dataset", "PATCH", f"{DATASETS}/{uuid.uuid4().hex}/documents/{uuid.uuid4().hex}", a.token, change)
    s.req(row, "malformed dataset id", "PATCH", f"{DATASETS}/not-an-id/documents/{uuid.uuid4().hex}", a.token, change)
    s.req(row, "as an outsider", "PATCH", theirs, b.token, change)
    s.errors(row, "PATCH", theirs, "PUT")
    s.req(f"DELETE {DATASETS}/{{dataset_id}}/documents", "cleanup of the detail sweep document", "DELETE", base, a.token, {"ids": [mine.rsplit("/", 1)[1]]})


def sweep_status_rows(s: Sweep, w: World) -> None:
    """``POST /api/v1/datasets/{dataset_id}/documents/batch-update-status`` on success and error paths (plan 04-17).

    The member's own document (uploaded through the real route, scanned under the upload row) is the one the member may switch; A's documents are
    the ones the member may not. Every switch that succeeded is undone and the member's document is removed at the end.
    """
    a, b, member = w.a, w.b, w.normal
    token = str(w.a_tokens[0]["token"])
    team_id = str(w.a_team_dataset["id"])
    base = f"{DATASETS}/{team_id}/documents"
    path = f"{base}/batch-update-status"
    private = f"{DATASETS}/{w.a_private_dataset['id']}/documents/batch-update-status"
    theirs = str(w.a_team_documents[0]["id"])
    files = [("file", ("leak-status-member.txt", ("leak status text. " * 40).encode(), "text/plain"))]
    made = s.req(f"POST {UPLOAD}", "document for the status sweep", "POST", f"{UPLOAD}?dataset_id={team_id}", member.token, files=files)
    mine = str(made.json()["data"][0]["id"])

    row = f"POST {DATASETS}/{{dataset_id}}/documents/batch-update-status"
    s.req(row, "success as owner (off)", "POST", path, a.token, {"doc_ids": [theirs], "status": "0"})
    s.req(row, "success as owner (on again)", "POST", path, a.token, {"doc_ids": [theirs], "status": "1"})
    s.req(row, "success with the catalogue body", "POST", path, a.token, {"doc_id": theirs, "status": "1"})
    s.req(row, "success as the uploading member", "POST", path, member.token, {"doc_ids": [mine], "status": "0"})
    s.req(row, "success with an API token", "POST", path, token, {"doc_ids": [theirs], "status": "1"})
    s.req(row, "another member's document", "POST", path, member.token, {"doc_ids": [theirs], "status": "0"})
    s.req(row, "no ids", "POST", path, a.token, {"status": "0"})
    s.req(row, "empty ids", "POST", path, a.token, {"doc_ids": [], "status": "0"})
    s.req(row, "ids that are not ids", "POST", path, a.token, {"doc_ids": ["not-hex"], "status": "0"})
    s.req(row, "bad status", "POST", path, a.token, {"doc_ids": [theirs], "status": "2"})
    s.req(row, "unknown field", "POST", path, a.token, {"doc_ids": [theirs], "status": "0", "run": "1"})
    s.req(row, "unknown document", "POST", path, a.token, {"doc_ids": [uuid.uuid4().hex], "status": "0"})
    s.req(row, "private dataset as a member", "POST", private, member.token, {"doc_ids": [str(w.a_private_documents[0]["id"])], "status": "0"})
    s.req(row, "absent dataset", "POST", f"{DATASETS}/{uuid.uuid4().hex}/documents/batch-update-status", a.token, {"doc_ids": [theirs], "status": "0"})
    s.req(row, "malformed dataset id", "POST", f"{DATASETS}/not-an-id/documents/batch-update-status", a.token, {"doc_ids": [theirs], "status": "0"})
    s.req(row, "as an outsider", "POST", path, b.token, {"doc_ids": [theirs], "status": "0"})
    s.errors(row, "POST", path, "PATCH")
    s.req(f"DELETE {DATASETS}/{{dataset_id}}/documents", "cleanup of the status sweep document", "DELETE", base, a.token, {"ids": [mine]})


def sweep_chunk_rows(s: Sweep, w: World) -> None:
    """The chunk list, add and patch rows on success and error paths (plan 04-18).

    A's second team document carries three chunks written to the real index host-side. The owner may change them; a normal member who did not upload the
    document may read but not write; an outsider and a member of a private dataset get the one 404. Every switch is put back. The chunk text used here
    is plain words.
    """
    a, b, member = w.a, w.b, w.normal
    token = str(w.a_tokens[0]["token"])
    team_id, doc_id = str(w.a_team_dataset["id"]), str(w.a_parsed_document["id"])
    chunk = w.a_parsed_chunks[0]
    base = f"{DATASETS}/{team_id}/documents/{doc_id}/chunks"
    private = f"{DATASETS}/{w.a_private_dataset['id']}/documents/{w.a_private_documents[0]['id']}/chunks"
    absent_doc = f"{DATASETS}/{team_id}/documents/{uuid.uuid4().hex}/chunks"

    row = f"GET {DATASETS}/{{dataset_id}}/documents/{{doc_id}}/chunks"
    s.req(row, "success as owner", "GET", base, a.token)
    s.req(row, "success as a member who may only read", "GET", base, member.token)
    s.req(row, "success with an API token", "GET", base, token)
    s.req(row, "success with keywords and a switch filter", "GET", f"{base}?keywords=what%20is%20(ledger&available=1&size=2&page=1", a.token)
    s.req(row, "size over the limit", "GET", f"{base}?size=101", a.token)
    s.req(row, "bad switch filter", "GET", f"{base}?available=2", a.token)
    s.req(row, "absent document", "GET", absent_doc, a.token)
    s.req(row, "private dataset as a member", "GET", private, member.token)
    s.req(row, "absent dataset", "GET", f"{DATASETS}/{uuid.uuid4().hex}/documents/{doc_id}/chunks", a.token)
    s.req(row, "malformed dataset id", "GET", f"{DATASETS}/not-an-id/documents/{doc_id}/chunks", a.token)
    s.req(row, "as an outsider", "GET", base, b.token)
    s.errors(row, "GET", base, "PUT")

    row = f"POST {DATASETS}/{{dataset_id}}/documents/{{doc_id}}/chunks"
    s.req(row, "success as owner", "POST", base, a.token, {"content_with_weight": "leak sweep owner note about ledgers"})
    s.req(row, "success with an API token", "POST", base, token, {"content_with_weight": "leak sweep token note about ledgers"})
    s.req(row, "member who did not upload the document", "POST", base, member.token, {"content_with_weight": "leak sweep member note"})
    s.req(row, "empty text", "POST", base, a.token, {"content_with_weight": "   "})
    s.req(row, "text too long", "POST", base, a.token, {"content_with_weight": "w" * 32001})
    s.req(row, "unknown field", "POST", base, a.token, {"content_with_weight": "leak sweep note", "origin": "parsed"})
    s.req(row, "no text", "POST", base, a.token, {})
    s.req(row, "absent document", "POST", absent_doc, a.token, {"content_with_weight": "leak sweep note"})
    s.req(row, "private dataset as a member", "POST", private, member.token, {"content_with_weight": "leak sweep note"})
    s.req(row, "absent dataset", "POST", f"{DATASETS}/{uuid.uuid4().hex}/documents/{doc_id}/chunks", a.token, {"content_with_weight": "leak sweep note"})
    s.req(row, "as an outsider", "POST", base, b.token, {"content_with_weight": "leak sweep note"})
    s.errors(row, "POST", base, "PUT")

    row = f"PATCH {DATASETS}/{{dataset_id}}/documents/{{doc_id}}/chunks/{{chunk_id}}"
    path = f"{base}/{chunk}"
    s.req(row, "success as owner (off)", "PATCH", path, a.token, {"available": False})
    s.req(row, "success as owner (on again)", "PATCH", path, a.token, {"available": True})
    s.req(row, "success as owner (text)", "PATCH", path, a.token, {"content_with_weight": "leak sweep edited ledger text"})
    s.req(row, "success with an API token", "PATCH", path, token, {"available": True})
    s.req(row, "member who did not upload the document", "PATCH", path, member.token, {"available": False})
    s.req(row, "no fields", "PATCH", path, a.token, {})
    s.req(row, "unknown field", "PATCH", path, a.token, {"available": False, "doc_id": doc_id})
    s.req(row, "text too long", "PATCH", path, a.token, {"content_with_weight": "w" * 32001})
    s.req(row, "chunk that is not a chunk id", "PATCH", f"{base}/not-a-chunk", a.token, {"available": False})
    s.req(row, "chunk of nobody", "PATCH", f"{base}/{doc_id}_999999", a.token, {"available": False})
    s.req(row, "absent document", "PATCH", f"{absent_doc}/{chunk}", a.token, {"available": False})
    s.req(row, "private dataset as a member", "PATCH", f"{private}/{doc_id}_0", member.token, {"available": False})
    s.req(row, "absent dataset", "PATCH", f"{DATASETS}/{uuid.uuid4().hex}/documents/{doc_id}/chunks/{chunk}", a.token, {"available": False})
    s.req(row, "as an outsider", "PATCH", path, b.token, {"available": False})
    s.errors(row, "PATCH", path, "PUT")


def sweep_chat_rows(s: Sweep, w: World) -> None:
    """The five assistant rows on success and error paths (plan 05-08).

    A's team assistant is open to every member and the owner's private one to nobody else, the owner and the admin included. Each row is tried as the owner,
    as a member, with an API token and as an outsider, with bad bodies, absent and malformed ids, and the bearer error cases. The provider key is already a
    registered secret, so any response that carried it would be flagged.
    """
    a, b, member, admin = w.a, w.b, w.normal, w.admin
    token = str(w.a_tokens[0]["token"])
    scope = {"tenant_id": a.tenant_id}
    team_dataset, private_dataset = str(w.a_team_dataset["id"]), str(w.a_private_dataset["id"])
    team, private = f"{CHATS}/{w.a_team_chat['id']}", f"{CHATS}/{w.a_private_chat['id']}"
    absent, malformed = f"{CHATS}/{uuid.uuid4().hex}", f"{CHATS}/not-an-id"
    model = {"llm_id": a_chat_id()}

    row = f"POST {CHATS}"
    made = s.req(row, "success as owner", "POST", CHATS, a.token, {"name": "leak sweep owner chat", **model})
    s.req(row, "success as owner (team, with a dataset and settings)", "POST", CHATS, a.token, {
        "name": "leak sweep team chat", "permission": "team", "kb_ids": [team_dataset], **model,
        "prompt_config": {"system": "Answer from the knowledge only.", "prologue": "Hello.", "empty_response": "Nothing found."},
        "llm_setting": {"temperature": 0}, "similarity_threshold": 0.3, "vector_similarity_weight": 0.5, "top_n": 4,
    })  # fmt: skip
    s.req(row, "success as a member", "POST", CHATS, member.token, {"name": "leak sweep member chat", **model, **scope})
    s.req(row, "success with an API token", "POST", CHATS, token, {"name": "leak sweep token chat", **model})
    s.req(row, "duplicate name", "POST", CHATS, a.token, {"name": "leak sweep owner chat", **model})
    s.req(row, "no body fields", "POST", CHATS, a.token, {})
    s.req(row, "name too long", "POST", CHATS, a.token, {"name": "n" * 200, **model})
    s.req(row, "unknown field", "POST", CHATS, a.token, {"name": "leak sweep unknown", "status": "0", **model})
    s.req(row, "mass assignment", "POST", CHATS, a.token, {"name": "leak sweep mass", "created_by": b.user_id, **model})
    s.req(row, "no chat model", "POST", CHATS, a.token, {"name": "leak sweep no model"})
    s.req(row, "unknown chat model", "POST", CHATS, a.token, {"name": "leak sweep bad model", "llm_id": "nothing@OpenAI-API-Compatible"})
    s.req(row, "team assistant with a private dataset", "POST", CHATS, a.token, {"name": "leak sweep not shared", "permission": "team", "kb_ids": [private_dataset], **model})
    s.req(row, "absent dataset", "POST", CHATS, a.token, {"name": "leak sweep absent dataset", "kb_ids": [uuid.uuid4().hex], **model})
    s.req(row, "dataset the member cannot open", "POST", CHATS, member.token, {"name": "leak sweep member private", "kb_ids": [private_dataset], **model, **scope})
    s.req(row, "setting out of range", "POST", CHATS, a.token, {"name": "leak sweep range", "top_n": 500, **model})
    s.req(row, "as an outsider naming the workspace", "POST", CHATS, b.token, {"name": "leak sweep outsider", **model, **scope})
    s.req(row, "as an outsider with the workspace's model", "POST", CHATS, b.token, {"name": "leak sweep outsider", **model})
    s.errors(row, "POST", CHATS, "PUT")

    row = f"GET {CHATS}"
    s.req(row, "success as owner", "GET", CHATS, a.token)
    s.req(row, "success as a member", "GET", f"{CHATS}?tenant_id={a.tenant_id}&page=1&page_size=5", member.token)
    s.req(row, "success as an admin", "GET", f"{CHATS}?tenant_id={a.tenant_id}", admin.token)
    s.req(row, "success with an API token", "GET", CHATS, token)
    s.req(row, "success with keywords that are wildcards", "GET", f"{CHATS}?keywords=%25_leak", a.token)
    s.req(row, "page size over the limit", "GET", f"{CHATS}?page_size=101", a.token)
    s.req(row, "page that is not a number", "GET", f"{CHATS}?page=one", a.token)
    s.req(row, "keywords too long", "GET", f"{CHATS}?keywords={'k' * 129}", a.token)
    s.req(row, "malformed workspace", "GET", f"{CHATS}?tenant_id=nope", a.token)
    s.req(row, "as an outsider naming the workspace", "GET", f"{CHATS}?tenant_id={a.tenant_id}", b.token)
    s.req(row, "as an outsider", "GET", CHATS, b.token)
    s.errors(row, "GET", CHATS, "PUT")

    row = f"GET {CHATS}/{{chat_id}}"
    s.req(row, "success as owner (team)", "GET", team, a.token)
    s.req(row, "success as owner (private)", "GET", private, a.token)
    s.req(row, "success as a member (team)", "GET", team, member.token)
    s.req(row, "success as an admin (team)", "GET", team, admin.token)
    s.req(row, "success with an API token", "GET", team, token)
    s.req(row, "private as a member", "GET", private, member.token)
    s.req(row, "private as an admin", "GET", private, admin.token)
    s.req(row, "absent id", "GET", absent, a.token)
    s.req(row, "malformed id", "GET", malformed, a.token)
    s.req(row, "as an outsider", "GET", team, b.token)
    s.req(row, "with an outsider's API token", "GET", team, w.b_api_token)
    s.errors(row, "GET", team, "POST")

    row = f"PUT {CHATS}/{{chat_id}}"
    mine = f"{CHATS}/{made.json()['data']['id']}"
    s.req(row, "success as owner (rename)", "PUT", mine, a.token, {"name": "leak sweep renamed"})
    s.req(row, "success as owner (settings)", "PUT", mine, a.token, {"top_n": 5, "prompt_config": {"prologue": "Welcome."}, "llm_setting": {"temperature": 0.2}, "rerank_id": None})
    s.req(row, "success with an API token", "PUT", mine, token, {"similarity_threshold": 0.25})
    s.req(row, "share with the team", "PUT", mine, a.token, {"permission": "team", "kb_ids": [team_dataset]})
    s.req(row, "team assistant as a member who did not create it", "PUT", mine, member.token, {"name": "leak sweep takeover"})
    s.req(row, "success as an admin on a team assistant", "PUT", mine, admin.token, {"top_n": 6})
    s.req(row, "no fields", "PUT", mine, a.token, {})
    s.req(row, "unknown field", "PUT", mine, a.token, {"status": "0"})
    s.req(row, "a field that cannot be cleared", "PUT", mine, a.token, {"name": None})
    s.req(row, "setting out of range", "PUT", mine, a.token, {"vector_similarity_weight": 2})
    s.req(row, "unknown chat model", "PUT", mine, a.token, {"llm_id": "nothing@OpenAI-API-Compatible"})
    s.req(row, "absent dataset", "PUT", mine, a.token, {"kb_ids": [uuid.uuid4().hex]})
    s.req(row, "team assistant with a private dataset", "PUT", mine, a.token, {"kb_ids": [private_dataset]})
    s.req(row, "name of another assistant", "PUT", mine, a.token, {"name": "leak sweep team chat"})
    s.req(row, "private as a member", "PUT", private, member.token, {"top_n": 3})
    s.req(row, "private as an admin", "PUT", private, admin.token, {"top_n": 3})
    s.req(row, "absent id", "PUT", absent, a.token, {"top_n": 3})
    s.req(row, "malformed id", "PUT", malformed, a.token, {"top_n": 3})
    s.req(row, "as an outsider", "PUT", team, b.token, {"top_n": 3})
    s.errors(row, "PUT", team, "POST")

    row = f"DELETE {CHATS}/{{chat_id}}"
    s.req(row, "team assistant as a member who did not create it", "DELETE", mine, member.token)
    s.req(row, "private as a member", "DELETE", private, member.token)
    s.req(row, "private as an admin", "DELETE", private, admin.token)
    s.req(row, "absent id", "DELETE", absent, a.token)
    s.req(row, "malformed id", "DELETE", malformed, a.token)
    s.req(row, "as an outsider", "DELETE", team, b.token)
    s.req(row, "success as an admin on a team assistant", "DELETE", mine, admin.token)
    token_chat = s.req(f"POST {CHATS}", "success for the token delete", "POST", CHATS, token, {"name": "leak sweep token delete", **model}).json()["data"]["id"]
    s.req(row, "success with an API token", "DELETE", f"{CHATS}/{token_chat}", token)
    own = s.req(f"POST {CHATS}", "success for the owner delete", "POST", CHATS, a.token, {"name": "leak sweep owner delete", **model}).json()["data"]["id"]
    s.req(row, "success as owner", "DELETE", f"{CHATS}/{own}", a.token)
    s.errors(row, "DELETE", team, "POST")


def sweep_chat_session_rows(s: Sweep, w: World) -> None:
    """Every plan 05-09 session row, including teammate and outsider refusals."""
    a, member, outsider = w.a, w.normal, w.b
    token = str(w.a_tokens[0]["token"])
    chat = str(w.a_team_chat["id"])
    base = f"{CHATS}/{chat}/sessions"
    own = f"{base}/{w.a_team_session['id']}"
    feedback = f"{own}/messages/{w.a_team_message_id}/feedback"
    absent = f"{base}/{uuid.uuid4().hex}"
    malformed = f"{base}/not-an-id"

    row = f"POST {CHATS}/{{chat_id}}/sessions"
    created = s.req(row, "success as owner", "POST", base, a.token, {})
    s.req(row, "success as member", "POST", base, member.token, {})
    s.req(row, "success with API token", "POST", base, token, {})
    s.req(row, "unknown field", "POST", base, a.token, {"user_id": outsider.user_id})
    s.req(row, "name too long", "POST", base, a.token, {"name": "n" * 256})
    s.req(row, "absent assistant", "POST", f"{CHATS}/{uuid.uuid4().hex}/sessions", a.token, {})
    s.req(row, "outsider", "POST", base, outsider.token, {})
    s.errors(row, "POST", base, "PUT")

    row = f"GET {CHATS}/{{chat_id}}/sessions"
    for label, who in (("owner", a.token), ("member", member.token), ("API token", token), ("outsider", outsider.token)):
        s.req(row, label, "GET", base, who)
    s.req(row, "bad page", "GET", base + "?page=0", a.token)
    s.req(row, "absent assistant", "GET", f"{CHATS}/{uuid.uuid4().hex}/sessions", a.token)
    s.errors(row, "GET", base, "PUT")

    row = f"GET {CHATS}/{{chat_id}}/sessions/{{session_id}}"
    for label, path, who in (
        ("owner", own, a.token), ("API token", own, token), ("teammate", own, member.token),
        ("outsider", own, outsider.token), ("absent id", absent, a.token), ("malformed id", malformed, a.token),
    ):
        s.req(row, label, "GET", path, who)
    s.req(row, "bad cursor", "GET", own + "?before=bad", a.token)
    s.errors(row, "GET", own, "PUT")

    row = f"POST {CHATS}/{{chat_id}}/sessions/{{session_id}}/messages/{{message_id}}/feedback"
    for label, path, who, body in (
        ("owner up", feedback, a.token, {"thumb": "up"}),
        ("owner clear", feedback, a.token, {"thumb": None}),
        ("API token", feedback, token, {"thumb": "down"}),
        ("teammate", feedback, member.token, {"thumb": "up"}),
        ("outsider", feedback, outsider.token, {"thumb": "up"}),
        ("absent message", f"{own}/messages/{uuid.uuid4().hex}/feedback", a.token, {"thumb": "up"}),
        ("malformed session", f"{malformed}/messages/{w.a_team_message_id}/feedback", a.token, {"thumb": "up"}),
        ("invalid thumb", feedback, a.token, {"thumb": "maybe"}),
        ("unknown field", feedback, a.token, {"thumb": "up", "status": "x"}),
    ):
        s.req(row, label, "POST", path, who, body)
    s.errors(row, "POST", feedback, "PUT")

    row = f"DELETE {CHATS}/{{chat_id}}/sessions/{{session_id}}"
    s.req(row, "teammate", "DELETE", own, member.token)
    s.req(row, "outsider", "DELETE", own, outsider.token)
    s.req(row, "absent id", "DELETE", absent, a.token)
    s.req(row, "malformed id", "DELETE", malformed, a.token)
    disposable = f"{base}/{created.json()['data']['id']}"
    s.req(row, "owner", "DELETE", disposable, a.token)
    token_session = s.req(f"POST {CHATS}/{{chat_id}}/sessions", "for token delete", "POST", base, token, {}).json()["data"]["id"]
    s.req(row, "API token", "DELETE", f"{base}/{token_session}", token)
    s.errors(row, "DELETE", own, "POST")


def sweep_completion_rows(s: Sweep, w: World) -> None:
    row = "POST /api/v1/chat/completions"
    path = "/api/v1/chat/completions"
    chat = str(w.a_private_chat["id"])
    body = {"chat_id": chat, "message": CHAT_QUESTION, "stream": False}
    s.req(row, "success as owner", "POST", path, w.a.token, body)
    s.req(row, "success with API token", "POST", path, str(w.a_tokens[0]["token"]), body)
    streamed = s.req(row, "stream success", "POST", path, w.a.token, {**body, "stream": True})
    assert streamed.status_code == 200 and streamed.text.endswith("data: [DONE]\n\n")
    s.req(row, "blank question", "POST", path, w.a.token, {**body, "message": "   "})
    s.req(row, "unknown field", "POST", path, w.a.token, {**body, "api_key": SENTINEL_PROVIDER_KEY})
    s.req(row, "absent assistant", "POST", path, w.a.token, {**body, "chat_id": uuid.uuid4().hex})
    s.req(row, "malformed assistant", "POST", path, w.a.token, {**body, "chat_id": "bad"})
    s.req(row, "private assistant as member", "POST", path, w.normal.token, body)
    s.req(row, "private assistant as outsider", "POST", path, w.b.token, body)
    s.errors(row, "POST", path, "GET")


def sweep_search_rows(s: Sweep, w: World) -> None:
    """The retrieval test on success and error paths (plan 05-04).

    A's team dataset holds the seeded chunks. The owner, a member and an API token may search it; a member who asks for the owner's private dataset, an
    outsider, an absent id, a malformed id and bad bodies are refused. The question text is a marker that the log test looks for afterwards.
    """
    a, b, member = w.a, w.b, w.normal
    token = str(w.a_tokens[0]["token"])
    path = f"{DATASETS}/search"
    team, private = [str(w.a_team_dataset["id"])], [str(w.a_private_dataset["id"])]
    scope = {"tenant_id": a.tenant_id}
    ask = {"question": SEARCH_QUESTION, "similarity_threshold": 0}

    row = f"POST {path}"
    s.req(row, "success as owner", "POST", path, a.token, {"dataset_ids": team, **ask})
    s.req(row, "success as a member", "POST", path, member.token, {"dataset_ids": team, **scope, **ask})
    s.req(row, "success with an API token", "POST", path, token, {"dataset_ids": team, **ask})
    options = {"doc_ids": [str(w.a_parsed_document["id"])], "top_k": 16, "fusion": "rrf", "size": 2, "page": 1, "vector_similarity_weight": 0.5}
    s.req(row, "success with every option", "POST", path, a.token, {"dataset_ids": team, **options, **ask})
    s.req(row, "missing question", "POST", path, a.token, {"dataset_ids": team})
    s.req(row, "blank question", "POST", path, a.token, {"dataset_ids": team, "question": "   "})
    s.req(row, "question too long", "POST", path, a.token, {"dataset_ids": team, "question": SEARCH_QUESTION + "w" * 2001})
    s.req(row, "unknown field", "POST", path, a.token, {"dataset_ids": team, "rerank": True, **ask})
    s.req(row, "threshold out of range", "POST", path, a.token, {"dataset_ids": team, "question": SEARCH_QUESTION, "similarity_threshold": 7})
    s.req(row, "absent dataset", "POST", path, a.token, {"dataset_ids": [uuid.uuid4().hex], **ask})
    s.req(row, "malformed dataset id", "POST", path, a.token, {"dataset_ids": ["not-an-id"], **ask})
    s.req(row, "private dataset as a member", "POST", path, member.token, {"dataset_ids": private, **scope, **ask})
    s.req(row, "as an outsider", "POST", path, b.token, {"dataset_ids": team, **scope, **ask})
    s.req(row, "outsider without naming the workspace", "POST", path, b.token, {"dataset_ids": team, **ask})
    s.errors(row, "POST", path, "GET")


def sweep_ingestion_rows(s: Sweep, w: World) -> None:
    """The ingestion summary, log list, one log entry, the embedding check and task status (plan 04-19).

    The seeded log entry and task belong to A's second team document. The embedding check reaches the loopback provider on success.
    """
    a, b, member = w.a, w.b, w.normal
    token = str(w.a_tokens[0]["token"])
    team = f"{DATASETS}/{w.a_team_dataset['id']}"
    private = f"{DATASETS}/{w.a_private_dataset['id']}"

    row = f"GET {DATASETS}/{{dataset_id}}/ingestions/summary"
    s.req(row, "success as owner", "GET", f"{team}/ingestions/summary", a.token)
    s.req(row, "success as a member", "GET", f"{team}/ingestions/summary", member.token)
    s.req(row, "success with an API token", "GET", f"{team}/ingestions/summary", token)
    s.req(row, "private dataset as a member", "GET", f"{private}/ingestions/summary", member.token)
    s.req(row, "absent dataset", "GET", f"{DATASETS}/{uuid.uuid4().hex}/ingestions/summary", a.token)
    s.req(row, "malformed dataset id", "GET", f"{DATASETS}/not-an-id/ingestions/summary", a.token)
    s.req(row, "as an outsider", "GET", f"{team}/ingestions/summary", b.token)
    s.errors(row, "GET", f"{team}/ingestions/summary", "PUT")

    row = f"GET {DATASETS}/{{dataset_id}}/ingestions"
    s.req(row, "success as owner", "GET", f"{team}/ingestions", a.token)
    s.req(row, "success with paging", "GET", f"{team}/ingestions?page=1&size=2", member.token)
    s.req(row, "success with an API token", "GET", f"{team}/ingestions", token)
    s.req(row, "size over the limit", "GET", f"{team}/ingestions?size=101", a.token)
    s.req(row, "page that is not a number", "GET", f"{team}/ingestions?page=x", a.token)
    s.req(row, "private dataset as a member", "GET", f"{private}/ingestions", member.token)
    s.req(row, "absent dataset", "GET", f"{DATASETS}/{uuid.uuid4().hex}/ingestions", a.token)
    s.req(row, "as an outsider", "GET", f"{team}/ingestions", b.token)
    s.errors(row, "GET", f"{team}/ingestions", "PUT")

    row = f"GET {DATASETS}/{{dataset_id}}/ingestions/{{log_id}}"
    path = f"{team}/ingestions/{w.a_log_id}"
    s.req(row, "success as owner", "GET", path, a.token)
    s.req(row, "success as a member", "GET", path, member.token)
    s.req(row, "success with an API token", "GET", path, token)
    s.req(row, "log id that is not an id", "GET", f"{team}/ingestions/not-an-id", a.token)
    s.req(row, "absent log", "GET", f"{team}/ingestions/{uuid.uuid4().hex}", a.token)
    s.req(row, "log of another dataset", "GET", f"{private}/ingestions/{w.a_log_id}", a.token)
    s.req(row, "private dataset as a member", "GET", f"{private}/ingestions/{w.a_log_id}", member.token)
    s.req(row, "absent dataset", "GET", f"{DATASETS}/{uuid.uuid4().hex}/ingestions/{w.a_log_id}", a.token)
    s.req(row, "as an outsider", "GET", path, b.token)
    s.errors(row, "GET", path, "PUT")

    row = f"POST {DATASETS}/{{dataset_id}}/embedding/check"
    s.req(row, "success as owner", "POST", f"{team}/embedding/check", a.token, {})
    s.req(row, "success with an API token", "POST", f"{team}/embedding/check", token, {})
    s.req(row, "member who may not manage the dataset", "POST", f"{team}/embedding/check", member.token, {})
    s.req(row, "model that is not in the workspace", "POST", f"{team}/embedding/check", a.token, {"embd_id": "missing-model@OpenAI-API-Compatible"})
    s.req(row, "unknown field", "POST", f"{team}/embedding/check", a.token, {"tenant_id": a.tenant_id})
    s.req(row, "absent dataset", "POST", f"{DATASETS}/{uuid.uuid4().hex}/embedding/check", a.token, {})
    s.req(row, "as an outsider", "POST", f"{team}/embedding/check", b.token, {})
    s.errors(row, "POST", f"{team}/embedding/check", "PUT")

    row = "GET /v1/task/status/{task_id}"
    path = f"/v1/task/status/{w.a_task_id}"
    s.req(row, "success as owner", "GET", path, a.token)
    s.req(row, "success as a member", "GET", path, member.token)
    s.req(row, "success with an API token", "GET", path, token)
    s.req(row, "task id that is not an id", "GET", "/v1/task/status/not-an-id", a.token)
    s.req(row, "absent task", "GET", f"/v1/task/status/{uuid.uuid4().hex}", a.token)
    s.req(row, "as an outsider", "GET", path, b.token)
    s.errors(row, "GET", path, "PUT")


def sweep_page_rows(s: Sweep, w: World) -> None:
    """The page image and the original file or text preview (plan 04-20). Binary bodies are scanned as text (D-19).

    A's first team document is a real one-page PDF and ``a_text_document`` is a text file; both are read as every kind of caller.
    """
    a, b, member = w.a, w.b, w.normal
    token = str(w.a_tokens[0]["token"])
    team = f"{DATASETS}/{w.a_team_dataset['id']}/documents"
    private = f"{DATASETS}/{w.a_private_dataset['id']}/documents"
    pdf, txt = str(w.a_team_documents[0]["id"]), str(w.a_text_document["id"])
    image = f"{team}/{pdf}/pages/1/image"
    content = f"{team}/{pdf}/content"

    row = f"GET {DATASETS}/{{dataset_id}}/documents/{{doc_id}}/pages/{{n}}/image"
    s.req(row, "success as owner", "GET", image, a.token)
    s.req(row, "success as a member", "GET", image, member.token)
    s.req(row, "success with an API token", "GET", image, token)
    s.req(row, "page beyond the last", "GET", f"{team}/{pdf}/pages/2/image", a.token)
    for bad in ("0", "abc", "99999999999999999999"):
        s.req(row, f"malformed page number {bad}", "GET", f"{team}/{pdf}/pages/{bad}/image", a.token)
    s.req(row, "a document that is not a PDF", "GET", f"{team}/{txt}/pages/1/image", a.token)
    s.req(row, "absent document", "GET", f"{team}/{uuid.uuid4().hex}/pages/1/image", a.token)
    s.req(row, "private dataset as a member", "GET", f"{private}/{w.a_private_documents[0]['id']}/pages/1/image", member.token)
    s.req(row, "absent dataset", "GET", f"{DATASETS}/{uuid.uuid4().hex}/documents/{pdf}/pages/1/image", a.token)
    s.req(row, "as an outsider", "GET", image, b.token)
    s.errors(row, "GET", image, "PUT")

    row = f"GET {DATASETS}/{{dataset_id}}/documents/{{doc_id}}/content"
    s.req(row, "success as owner", "GET", content, a.token)
    s.req(row, "success as a member", "GET", content, member.token)
    s.req(row, "success with an API token", "GET", content, token)
    s.req(row, "text preview as owner", "GET", f"{team}/{txt}/content?format=text", a.token)
    s.req(row, "text preview as a member", "GET", f"{team}/{txt}/content?format=text", member.token)
    s.req(row, "text preview of a PDF", "GET", f"{content}?format=text", a.token)
    s.req(row, "unknown format", "GET", f"{content}?format=html", a.token)
    s.req(row, "absent document", "GET", f"{team}/{uuid.uuid4().hex}/content", a.token)
    s.req(row, "private dataset as a member", "GET", f"{private}/{w.a_private_documents[0]['id']}/content", member.token)
    s.req(row, "absent dataset", "GET", f"{DATASETS}/{uuid.uuid4().hex}/documents/{pdf}/content", a.token)
    s.req(row, "as an outsider", "GET", content, b.token)
    s.req(row, "text preview as an outsider", "GET", f"{team}/{txt}/content?format=text", b.token)
    s.errors(row, "GET", content, "PUT")


def sweep_document_image_rows(s: Sweep, w: World) -> None:
    from test.helpers.document_assets import owned_image

    row = "GET /api/v1/documents/images/{image_id}"
    image = "/api/v1/documents/images/" + owned_image(w)
    for label, token in (("owner", w.a.token), ("member", w.normal.token), ("outsider", w.b.token), ("API token", str(w.a_tokens[0]["token"]))):
        s.req(row, label, "GET", image, token)
    s.req(row, "absent", "GET", "/api/v1/documents/images/" + uuid.uuid4().hex, w.a.token)
    s.req(row, "malformed", "GET", "/api/v1/documents/images/bad", w.a.token)
    s.errors(row, "GET", image, "PUT")


def sweep_dataset_artifact_rows(s: Sweep, w: World) -> None:
    from test.helpers.dataset_artifacts import owned_artifact

    owner, member, outsider = w.a.token, w.normal.token, w.b.token
    token = str(w.a_tokens[0]["token"])
    team = f"{DATASETS}/{w.a_team_dataset['id']}"
    private = f"{DATASETS}/{w.a_private_dataset['id']}"
    filename = owned_artifact(w)
    artifact = f"/api/v1/documents/artifact/{filename}"
    row = "GET /api/v1/documents/artifact/{filename}"
    for label, credential in (("owner", owner), ("member", member), ("API token", token), ("outsider", outsider)):
        s.req(row, label, "GET", artifact, credential)
    s.req(row, "absent", "GET", f"/api/v1/documents/artifact/{uuid.uuid4().hex}.json", owner)
    s.req(row, "malformed", "GET", "/api/v1/documents/artifact/bad.json", owner)
    s.errors(row, "GET", artifact, "PUT")

    row = f"DELETE {DATASETS}/{{dataset_id}}/{{index_type}}"
    s.req(row, "member refused", "DELETE", f"{team}/raptor", member)
    s.req(row, "outsider refused", "DELETE", f"{team}/raptor", outsider)
    s.req(row, "unsupported type", "DELETE", f"{team}/source", owner)
    s.req(row, "owner delete", "DELETE", f"{team}/raptor", owner)
    s.req(row, "idempotent retry", "DELETE", f"{team}/raptor", owner)
    s.errors(row, "DELETE", f"{team}/raptor", "POST")

    row = f"GET {DATASETS}/{{dataset_id}}/artifacts/alteration"
    s.req(row, "owner history", "GET", f"{team}/artifacts/alteration?page=1&size=1", owner)
    s.req(row, "member history", "GET", f"{team}/artifacts/alteration", member)
    s.req(row, "API token history", "GET", f"{team}/artifacts/alteration", token)
    s.req(row, "private refused", "GET", f"{private}/artifacts/alteration", member)
    s.req(row, "bad page", "GET", f"{team}/artifacts/alteration?page=0", owner)
    s.errors(row, "GET", f"{team}/artifacts/alteration", "POST")


def sealed_envelopes(tenant_id: str) -> list[str]:
    """Every sealed provider key stored for one workspace (the ``v1:`` envelopes), read straight from MySQL."""
    conn = root_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("USE `rag_flow`")
            cur.execute("SELECT DISTINCT `api_key` FROM `tenant_llm` WHERE `tenant_id` = %s AND `api_key` LIKE 'v1:%%'", (tenant_id,))
            return [str(envelope) for (envelope,) in cur.fetchall()]
    finally:
        conn.close()


def collect_database_secrets(s: Sweep) -> None:
    """Hashes and stored access tokens of every account the sweep touched, read back from MySQL."""
    ids = [acc.user_id for acc in s.registry.created]
    if not ids:
        return
    conn = root_connection()
    try:
        with conn.cursor() as cur:
            cur.execute("USE `rag_flow`")
            for acc in s.registry.created:  # sealed provider keys: the envelope must never be shown either
                cur.execute("SELECT DISTINCT `api_key` FROM `tenant_llm` WHERE `tenant_id` = %s AND `api_key` LIKE 'v1:%%'", (acc.tenant_id,))
                for (envelope,) in cur.fetchall():
                    s.secret("a sealed provider key envelope", str(envelope), frozenset())
            for user_id in ids:
                cur.execute("SELECT `password`, `access_token` FROM `user` WHERE `id` = %s", (user_id,))
                for password_hash, access_token in cur.fetchall():
                    s.secret("a stored password hash", str(password_hash or ""))
                    s.secret("a stored access token", str(access_token or ""), frozenset({LOGIN}))
    finally:
        conn.close()


def infrastructure_secrets() -> list[Secret]:
    out: list[Secret] = []
    for key, value in stack_env().items():
        if any(word in key.upper() for word in ("PASSWORD", "SECRET", "_KEY")) and len(value) >= 6:
            out.append(Secret(f"stack setting {key}", value))
    return out


@pytest.fixture(scope="module")
def sweep(ingress: httpx.Client) -> Iterator[Sweep]:
    registry = AccountRegistry(BASE_URL)
    with running_stack_fake_provider() as fake, httpx.Client(base_url=BASE_URL, timeout=60.0, follow_redirects=False) as client:
        s = Sweep(client, registry)
        try:
            s.secret("the shared test password", TEST_PASSWORD)
            sweep_public_rows(s)
            main = s.account("leakmain")
            sweep_session_rows(s, main)
            sweep_account_rows(s)
            sweep_password_reset_rows(s)
            world = build_world(client, registry, fake)
            for acc in (world.a, world.b, world.pending, world.admin, world.normal, world.victim, world.spare):
                s.secret("a session token of the tenant world", acc.token, frozenset({LOGIN}))
            sweep_tenant_rows(s, world)
            sweep_provider_rows(s, world)
            sweep_model_rows(s, world)
            backends = "/api/v1/parser-backends"
            s.req(f"GET {backends}", "success as owner", "GET", backends, world.a.token)
            s.errors(f"GET {backends}", "GET", backends)
            sweep_dataset_rows(s, world)
            sweep_upload_rows(s, world)
            sweep_document_rows(s, world)
            sweep_dataset_write_rows(s, world)
            sweep_dataset_tag_rows(s, world)
            sweep_document_metadata_rows(s, world)
            sweep_dataset_job_rows(s, world)
            sweep_parse_rows(s, world)
            sweep_detail_rows(s, world)
            sweep_status_rows(s, world)
            sweep_chunk_rows(s, world)
            sweep_ingestion_rows(s, world)
            sweep_search_rows(s, world)
            sweep_chat_rows(s, world)
            sweep_chat_session_rows(s, world)
            sweep_completion_rows(s, world)
            sweep_page_rows(s, world)
            sweep_document_image_rows(s, world)
            sweep_dataset_artifact_rows(s, world)
            collect_database_secrets(s)
            s.secrets.extend(infrastructure_secrets())
            yield s
        finally:
            registry.cleanup()


# --- the sweep ----------------------------------------------------------------------------------------------------


@pytest.mark.e2e
def test_every_implemented_row_is_exercised_on_a_success_and_an_error_path(sweep: Sweep) -> None:
    rows = implemented_rows()
    seen: dict[str, list[int]] = {}
    for row, _label, resp in sweep.responses:
        seen.setdefault(row, []).append(resp.status_code)
    missing = [r for r in rows if r not in seen]
    assert not missing, f"registry rows the leak sweep never called: {missing}; add them to the exercisers in test/testcases/test_response_leaks.py"
    unknown = [r for r in seen if r not in rows]
    assert not unknown, f"sweep rows that are not implemented registry rows: {unknown}"
    no_success = [r for r in rows if not any(200 <= c < 300 for c in seen[r])]
    no_error = [r for r in rows if not any(c >= 400 for c in seen[r])]
    assert not no_success, f"rows without a success response: {no_success}"
    assert not no_error, f"rows without an error response: {no_error}"
    assert len(sweep.responses) >= 2 * len(rows)


@pytest.mark.e2e
def test_no_response_leaks_a_credential_a_hash_or_an_internal_column(sweep: Sweep) -> None:
    findings: list[str] = []
    for row, label, resp in sweep.responses:
        findings += scan_response(row, label, dict(resp.headers), resp.text, sweep.secrets)
    assert not findings, "\n".join(findings)
    assert len(sweep.secrets) >= 20, "the sweep should have collected the run's secrets, hashes and stored tokens"


@pytest.mark.e2e
def test_the_sweep_stored_the_sentinel_sealed_and_the_provider_error_echoed_a_key(sweep: Sweep) -> None:
    """The proofs below are only worth something if the sweep really sent the sentinel, sealed it, and provoked the echo path."""
    assert sweep.envelopes, "the sentinel save stored a sealed envelope"
    assert all(ENVELOPE.match(e) for e in sweep.envelopes) and all(SENTINEL_PROVIDER_KEY not in e for e in sweep.envelopes)
    echoed = [resp for row, label, resp in sweep.responses if label == "provider echoes a key"]
    assert len(echoed) == 1 and echoed[0].status_code >= 400
    assert SECRET_ECHO_KEY not in echoed[0].text and not KEY_SHAPE.search(echoed[0].text)
    kinds = {label for _row, label, _resp in sweep.responses}
    assert {"success (new key)", "refused by the provider"} <= kinds


@pytest.mark.e2e
def test_no_log_line_of_the_stack_carries_the_sentinel_key_a_fragment_of_it_or_its_envelope(sweep: Sweep) -> None:
    """The ``app`` container's output (Nginx access lines, the Go lines and the Python lines) from the sweep's start. Only counts are shown."""
    proc = compose("logs", "--no-color", "--no-log-prefix", "--since", sweep.started, "app", timeout=170)
    assert proc.returncode == 0, "docker compose logs failed"
    text = proc.stdout + proc.stderr
    assert "/api/v1/providers" in text, "the sweep's own requests are in the log window, so an empty result means something"
    assert text.count(SENTINEL_PROVIDER_KEY) == 0, "the sentinel key appears in the container log"
    windows = {SENTINEL_PROVIDER_KEY[i : i + LOG_WINDOW] for i in range(len(SENTINEL_PROVIDER_KEY) - LOG_WINDOW + 1)}
    leaked = sorted(w for w in windows if w in text)
    assert not leaked, f"{len(leaked)} fragment(s) of the sentinel key of {LOG_WINDOW} characters appear in the container log"
    assert text.count(SECRET_ECHO_KEY) == 0, "a key quoted by the provider's error appears in the container log"
    for envelope in sweep.envelopes:
        assert text.count(envelope) == 0, "a stored envelope appears in the container log"


@pytest.mark.e2e
def test_the_login_token_is_returned_only_by_login(sweep: Sweep) -> None:
    holders = {row for row, _l, resp in sweep.responses if resp.status_code < 300 and '"token"' in resp.text.replace(" ", "")}
    assert holders <= CREDENTIAL_ROWS, f"a token field appears in {holders - CREDENTIAL_ROWS}"
    assert LOGIN in holders


# --- the scanner itself has teeth ---------------------------------------------------------------------------------


@pytest.mark.unit
@pytest.mark.parametrize(
    ("row", "body", "needle"),
    [
        ("GET /v1/user/info", {"data": {"password": "x"}}, "forbidden field"),
        ("GET /v1/user/info", {"data": {"nested": [{"Access_Token": "x"}]}}, "forbidden field"),
        ("GET /v1/user/info", {"data": {"note": "pbkdf2:sha256:600000$salt$hash"}}, "password hash"),
        ("GET /v1/user/info", {"data": {"token": "x"}}, "credential field"),
        ("POST /api/v1/auth/password/forgot/otp", {"data": {"reset_ticket": "x"}}, "forbidden field"),
        ("GET /v1/tenant/list", {"data": [{"status": "1"}]}, "forbidden field"),
    ],
)
def test_scanner_flags_planted_leaks(row: str, body: dict[str, Any], needle: str) -> None:
    findings = scan_response(row, "planted", {}, json.dumps(body), [])
    assert findings and needle in findings[0]


@pytest.mark.unit
def test_scanner_flags_secret_values_by_value_and_never_prints_them() -> None:
    secret = Secret("a planted password", "planted-secret-value-123")
    findings = scan_response("GET /v1/user/info", "planted", {"X-Echo": "planted-secret-value-123"}, json.dumps({"data": {"harmless": "planted-secret-value-123"}}), [secret])
    assert len(findings) == 1 and "a planted password" in findings[0]
    assert "planted-secret-value-123" not in findings[0]
    allowed = Secret("a token", "planted-secret-value-123", frozenset({LOGIN}))
    assert scan_response(LOGIN, "login", {}, json.dumps({"data": {"token": "planted-secret-value-123"}}), [allowed]) == []
    bounded = Secret("an otp", "123456", bounded=True)
    assert scan_response("GET /health", "x", {}, json.dumps({"id": "a123456b", "n": 1234567}), [bounded]) == []
    assert len(scan_response("GET /health", "x", {}, json.dumps({"n": "code 123456."}), [bounded])) == 1


@pytest.mark.unit
def test_scanner_accepts_the_documented_fields() -> None:
    assert scan_response(VERIFY, "ok", {}, json.dumps({"data": {"reset_ticket": "t"}}), []) == []
    assert scan_response(LOGIN, "ok", {"set-cookie": "ragflow_auth=abc"}, json.dumps({"data": {"token": "t", "user": {"id": "1"}}}), [Secret("s", "abc", frozenset())]) == []
    assert scan_response("GET /api/v1/system/tokens", "ok", {}, json.dumps({"data": [{"token": "t", "beta": "b", "create_time": 1}]}), []) == []


@pytest.mark.unit
@pytest.mark.parametrize(
    ("text", "kind"),
    [
        (json.dumps({"data": {"note": SENTINEL_PROVIDER_KEY}}), "provider API key"),
        (json.dumps({"data": {"anything": "sk-" + "a" * 20}}), "provider API key"),
        (json.dumps({"message": "Incorrect API key provided: " + SECRET_ECHO_KEY}), "provider API key"),
        (json.dumps({"data": {"x": "v1:k1:" + "A" * 24}}), "sealed key envelope"),
        ("plain text v1:key01:" + "Zz_-" * 6, "sealed key envelope"),
    ],
)
def test_scanner_flags_key_shapes_and_envelopes_in_any_row_and_never_prints_them(text: str, kind: str) -> None:
    for row in ("GET /api/v1/providers", "GET /health", LOGIN):
        findings = scan_response(row, "planted", {}, text, [])
        assert any(kind in f for f in findings), (row, findings)
        assert all("sk-" not in f and "v1:k1" not in f and "FAKE" not in f for f in findings)
    assert any("headers" in f and kind in f for f in scan_response("GET /health", "planted", {"X-Echo": text}, "{}", []))


@pytest.mark.unit
def test_scanner_does_not_flag_ordinary_words_that_resemble_a_key_prefix() -> None:
    body = json.dumps({"data": {"used_tokens": 12, "task": "sk-short", "risk": "risk-score", "model": "sk-" + "a" * 19, "version": "v1:", "path": "/api/v1/datasets", "ratio": "v1:2"}})
    assert scan_response("GET /api/v1/models", "benign", {"Content-Type": "application/json"}, body, []) == []


@pytest.mark.e2e
def test_the_retrieval_test_answered_and_no_log_line_holds_the_question_text(sweep: Sweep) -> None:
    """The retrieval rows really ran (a success and a refusal), and the question text they carried is in no log line of the stack."""
    row = f"POST {DATASETS}/search"
    statuses = [resp.status_code for r, _label, resp in sweep.responses if r == row]
    assert any(code == 200 for code in statuses) and any(code == 404 for code in statuses) and any(code == 400 for code in statuses), statuses
    for r, _label, resp in sweep.responses:
        if r == row:
            assert SEARCH_QUESTION not in resp.text, "an answer echoes the question"
    proc = compose("logs", "--no-color", "--no-log-prefix", "--since", sweep.started, "app", timeout=170)
    assert proc.returncode == 0, "docker compose logs failed"
    text = proc.stdout + proc.stderr
    assert "/api/v1/datasets/search" in text, "the retrieval requests are in the log window, so an empty result means something"
    assert text.count(SEARCH_QUESTION) == 0, "the question text appears in the container log"
    assert text.count(CHAT_QUESTION) == 0, "the chat question appears in the container log"
