"""CRUD da coleção wardrobe_items no Firestore."""

import logging
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone

from google.api_core.exceptions import GoogleAPIError
from google.auth.exceptions import GoogleAuthError
from google.cloud import firestore
from google.cloud.firestore_v1.base_query import FieldFilter

from services import ServiceError

logger = logging.getLogger(__name__)


class DatabaseError(ServiceError):
    pass


@contextmanager
def _handle_errors():
    try:
        yield
    except (GoogleAPIError, GoogleAuthError) as exc:
        logger.exception("Erro no Firestore")
        raise DatabaseError("Falha ao acessar o banco de dados.") from exc


def _to_dict(snapshot) -> dict:
    item = snapshot.to_dict()
    item["id"] = snapshot.id
    if isinstance(item.get("created_at"), datetime):
        item["created_at"] = item["created_at"].isoformat()
    return item


class DbService:
    def __init__(self, config):
        client = firestore.Client(project=config.gcp_project_id)
        self._items = client.collection(config.firestore_collection)

    @staticmethod
    def new_id() -> str:
        return uuid.uuid4().hex

    def create(self, item_id: str, data: dict) -> dict:
        record = {**data, "created_at": datetime.now(timezone.utc)}
        with _handle_errors():
            self._items.document(item_id).create(record)
        return {**record, "id": item_id, "created_at": record["created_at"].isoformat()}

    def get(self, item_id: str) -> dict | None:
        with _handle_errors():
            snapshot = self._items.document(item_id).get()
        return _to_dict(snapshot) if snapshot.exists else None

    def list(self, categoria: str | None = None, exclude: str | None = None) -> list[dict]:
        query = self._items
        if categoria:
            query = query.where(filter=FieldFilter("categoria", "==", categoria))
        elif exclude:
            query = query.where(filter=FieldFilter("categoria", "!=", exclude))
        with _handle_errors():
            items = [_to_dict(doc) for doc in query.stream()]
        # Ordena em memória para não exigir índice composto.
        return sorted(items, key=lambda i: i.get("created_at", ""), reverse=True)

    def update(self, item_id: str, data: dict) -> None:
        with _handle_errors():
            self._items.document(item_id).update(data)

    def delete(self, item_id: str) -> None:
        with _handle_errors():
            self._items.document(item_id).delete()
