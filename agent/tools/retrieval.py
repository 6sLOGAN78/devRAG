"""Run the existing scoped retrieval service as a workflow component."""
from agent.dsl import Json
from agent.state import RunState
from api.db.services import retrieval_service
from api.db.services.auth_service import Principal
from api.db.services.tenant_scope import ActingScope
from api.utils.blocking import PROVIDER_EXECUTOR, run_blocking
from common.settings import Settings


class Retrieval:
    def __init__(
        self, settings: Settings, principal: Principal, scope: ActingScope, sources: dict[str, dict[str, Json]],
    ) -> None:
        self.settings = settings
        self.principal = principal
        self.scope = scope
        self.sources = sources

    async def run(self, params: dict[str, Json], state: RunState) -> dict[str, Json]:
        query = dict(params)
        query.setdefault("question", query.pop("query", state.system("query")))
        result = await run_blocking(
            PROVIDER_EXECUTOR, retrieval_service.search, self.principal, self.scope, query, self.settings,
            timeout=self.settings.chat.stream_deadline_seconds,
        )
        chunks = result["chunks"]
        self.sources.update({row["chunk_id"]: row for row in chunks})
        return {"chunks": chunks, "total": result["total"]}
