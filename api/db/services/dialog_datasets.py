"""Dataset facts an assistant binding depends on (plan 05-07; D-10, D-25).

Everything here needs an open connection scope of the caller and opens none itself, because a nested scope would close the caller's.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from api.db.models import Dialog, Knowledgebase
from api.db.services.dialog_rules import MAX_STORED_KB_IDS
from api.db.services.service_errors import Kind, ServiceError
from api.db.services.tenant_scope import PERMISSION_TEAM, dataset_visible
from api.utils import reasons

_VALID = "1"  # knowledgebase.status: 1 is a live dataset


@dataclass(frozen=True)
class Dataset:
    id: str
    tenant_id: str
    created_by: str
    permission: str
    embd_id: str


def dataset_not_found() -> ServiceError:
    return ServiceError(Kind.NOT_FOUND, reasons.DATASET_NOT_FOUND, "not found")


def live_datasets(ids: Iterable[str], *, lock: bool = False) -> dict[str, Dataset]:
    """The live datasets among ``ids`` (a deleted or wasted dataset is simply absent). Needs an open connection scope.

    ``lock`` holds the rows until the caller's transaction ends, so that no embedding model changes between the check and the save
    (``paired_with_other_model`` is the other half)."""
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return {}
    rows = Knowledgebase.select(Knowledgebase.id, Knowledgebase.tenant_id, Knowledgebase.created_by, Knowledgebase.permission, Knowledgebase.embd_id).where(
        Knowledgebase.id.in_(wanted) & (Knowledgebase.status == _VALID)
    )
    if lock:
        rows = rows.order_by(Knowledgebase.id).for_update()  # one order for every caller
    return {r.id: Dataset(r.id, r.tenant_id, r.created_by, r.permission, r.embd_id) for r in rows}


def openable(dataset: Dataset, tenant_id: str, user_id: str) -> bool:
    """The dataset belongs to the assistant's workspace and the user may open it (``dataset_visible``)."""
    return dataset.tenant_id == tenant_id and dataset_visible(dataset.created_by, dataset.permission, user_id, True)


def usable_ids(tenant_id: str, user_id: str, ids: Sequence[str], known: Mapping[str, Dataset]) -> list[str]:
    return [i for i in ids if i in known and openable(known[i], tenant_id, user_id)]


def requested_datasets(requested: Sequence[str], tenant_id: str, user_id: str) -> dict[str, Dataset]:
    """Each requested dataset exists, is in the workspace and is openable by the saver (else ``dataset_not_found``); one embedding model.

    Locks the rows, so it needs an open transaction."""
    known = live_datasets(requested, lock=True)
    if any(i not in known or not openable(known[i], tenant_id, user_id) for i in requested):
        raise dataset_not_found()
    if len({known[i].embd_id for i in requested}) > 1:
        raise ServiceError(Kind.INVALID, reasons.EMBEDDING_MISMATCH, "those datasets use different embedding models")
    return known


def require_shareable(ids: Sequence[str], known: Mapping[str, Dataset], tenant_id: str, user_id: str) -> None:
    """409 ``assistant_dataset_not_shared`` when a live dataset among ``ids`` is not ``team``; the offenders named are only ones the caller can open."""
    offenders = [known[i] for i in ids if i in known and known[i].permission != PERMISSION_TEAM]
    if offenders:
        shown = [d.id for d in offenders if openable(d, tenant_id, user_id)]
        raise ServiceError(
            Kind.CONFLICT, reasons.ASSISTANT_DATASET_NOT_SHARED, "a shared assistant can only use datasets that are shared with the team", data={"dataset_ids": shown}
        )


def next_kb_ids(stored: Sequence[str], requested: Sequence[str], tenant_id: str, user_id: str, known: Mapping[str, Dataset]) -> list[str]:
    """The stored ids after a save that sends ``requested``: the live ids the saver cannot open stay, the saver's own choice follows (D-25)."""
    kept = [i for i in stored if i in known and not openable(known[i], tenant_id, user_id)]
    merged = kept + [i for i in requested if i not in kept]
    if len(merged) > MAX_STORED_KB_IDS:
        raise ServiceError(Kind.INVALID, reasons.FIELDS_INVALID, "too many datasets are bound to this assistant")
    adds = any(i not in stored for i in requested)  # an already mixed assistant can still be edited and narrowed
    if adds and len({known[i].embd_id for i in merged}) > 1:  # ``requested`` agrees with itself, so a kept dataset differs
        raise ServiceError(
            Kind.CONFLICT, reasons.EMBEDDING_MISMATCH, "this assistant also uses a dataset you cannot open, with a different embedding model", data={"hidden": True}
        )
    return merged


def paired_with_other_model(tenant_id: str, dataset_id: str, embd_id: str) -> bool:
    """Whether any assistant pairs ``dataset_id`` with a live dataset whose embedding model is not ``embd_id``. Needs an open connection scope.

    Private assistants of other members count too, so the caller learns only yes or no: no number, name or id.

    One question is embedded once per turn, so such an assistant could answer nothing. For a race-free answer, call it in the transaction
    that already holds the dataset's row lock."""
    bound = [
        [i for i in row.kb_ids if i != dataset_id]
        for row in Dialog.select(Dialog.kb_ids).where((Dialog.tenant_id == tenant_id) & (Dialog.status == _VALID))
        if isinstance(row.kb_ids, list) and dataset_id in row.kb_ids
    ]
    known = live_datasets(i for ids in bound for i in ids)
    return any(i in known and known[i].embd_id != embd_id for ids in bound for i in ids)
