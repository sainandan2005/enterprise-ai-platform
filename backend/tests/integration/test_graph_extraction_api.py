"""API-level tests for the document graph sync lifecycle hooks."""
import io
from pathlib import Path

import pytest

API = "/api/v1"


async def _login(client, email, password="password123") -> dict:
    r = await client.post(f"{API}/auth/login", json={"email": email, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['data']['access_token']}"}


class _GraphRecorder:
    def __init__(self):
        self.indexed = []
        self.deleted = []

    async def index_document(self, document, chunks):
        self.indexed.append((document.id, len(chunks)))
        return {"enabled": True, "entities": 1, "relationships": 1}

    async def delete_document(self, document_id):
        self.deleted.append(document_id)


@pytest.mark.asyncio
async def test_upload_reindex_delete_invoke_graph_lifecycle(client, admin_user):
    from app.main import app

    container = app.state.container
    recorder = _GraphRecorder()
    old_graph = container.graph_ingestion
    old_ingestion_graph = container.ingestion._graph_ingestion
    container.graph_ingestion = recorder
    container.ingestion._graph_ingestion = recorder

    body = b"# Org Directory\n\nMaya Rao manages the Data Platform project."
    headers = await _login(client, "admin@test.local")
    upload = await client.post(
        f"{API}/documents", headers=headers,
        files={"file": ("org.md", io.BytesIO(body), "text/markdown")},
        data={"department": "Data Engineering", "security_level": "Internal",
              "allowed_roles": "Administrator,Engineering"},
    )
    assert upload.status_code == 201, upload.text
    document = upload.json()["data"]
    doc_id = document["id"]
    try:
        assert recorder.indexed == [(doc_id, document["chunk_count"])]

        reindex = await client.post(f"{API}/documents/{doc_id}/reindex", headers=headers)
        assert reindex.status_code == 200, reindex.text
        assert len(recorder.indexed) == 2
        assert recorder.indexed[-1][0] == doc_id

        deleted = await client.delete(f"{API}/documents/{doc_id}", headers=headers)
        assert deleted.status_code == 200, deleted.text
        assert recorder.deleted == [doc_id]
    finally:
        container.graph_ingestion = old_graph
        container.ingestion._graph_ingestion = old_ingestion_graph
        upload_dir = Path(container._settings.upload_dir)
        for path in upload_dir.glob(f"{doc_id}.*"):
            path.unlink(missing_ok=True)
