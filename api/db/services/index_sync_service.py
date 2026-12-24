"""Finish index copies that a failed or interrupted settings change left behind (audit R3 WR-02, R-273)."""
from __future__ import annotations

import logging

from api.db.database import DB
from api.db.models import Document, Knowledgebase
from api.db.services import index_sync_markers as markers
from api.db.services.document_metadata_service import write_index_metadata
from api.db.services.knowledgebase_service import _named_lock, require_no_running_job, upload_lock_name, write_index_pagerank
from api.db.services.service_errors import ServiceError
from common.doc_store.doc_store_base import DocStoreConnection, DocStoreError

logger = logging.getLogger(__name__)
MARKERS_PER_PASS = 20


def repair_pending(store: DocStoreConnection) -> None:
    """One bounded pass. Whatever cannot be repaired now keeps its note and is tried again later."""
    with DB.connection_context():
        work = markers.pending(MARKERS_PER_PASS)
    for item in work:
        try:
            with _named_lock(upload_lock_name(item.dataset_id), 1, "the dataset is busy"):
                done = _repair(store, item)
        except (ServiceError, DocStoreError) as exc:
            logger.warning("index sync postponed dataset=%s error=%s", item.dataset_id, type(exc).__name__)
            done = False
        if not done:
            with DB.connection_context():
                markers.postpone(item.dataset_id)


def _repair(store: DocStoreConnection, item: markers.Pending) -> bool:
    with DB.connection_context():
        dataset = Knowledgebase.get_or_none(Knowledgebase.id == item.dataset_id)
        if dataset is None or dataset.status != "1":
            markers.clear_documents(list(item.document_ids))
            markers.clear_pagerank(item.dataset_id)
            return True
        if Document.select(Document.id).where((Document.kb_id == dataset.id) & (Document.run == "1")).exists():
            return False
        require_no_running_job(dataset.id, "a dataset job is running")
        stored = {row.id: row.meta_fields or {} for row in Document.select(Document.id, Document.meta_fields).where(
            (Document.kb_id == dataset.id) & Document.id.in_(list(item.document_ids) or [""]))}
        markers.clear_documents([document_id for document_id in item.document_ids if document_id not in stored])
    if item.pagerank:
        if not write_index_pagerank(store, dataset.tenant_id, dataset.id, int(dataset.pagerank or 0)):
            return False
        with DB.connection_context():
            markers.clear_pagerank(dataset.id)
    for document_id, value in stored.items():
        if not write_index_metadata(store, dataset.tenant_id, dataset.id, document_id, value):
            return False
        with DB.connection_context():
            markers.clear_documents([document_id])
    logger.info("index sync finished dataset=%s documents=%d pagerank=%s", dataset.id, len(stored), item.pagerank)
    return True
