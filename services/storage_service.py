"""Upload no Cloud Storage (bucket privado) e Signed URLs V4."""

import logging
import threading
import time
from datetime import timedelta

import google.auth
from google.api_core.exceptions import GoogleAPIError, NotFound
from google.auth.exceptions import GoogleAuthError
from google.auth.transport.requests import Request
from google.cloud import storage
from google.oauth2 import service_account

from services import ServiceError

logger = logging.getLogger(__name__)


class StorageError(ServiceError):
    pass


class StorageService:
    def __init__(self, config):
        self._credentials, _ = google.auth.default(
            scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
        client = storage.Client(project=config.gcp_project_id, credentials=self._credentials)
        self._bucket = client.bucket(config.gcs_bucket_name)
        self._signer_email = config.gcs_signing_service_account
        self._ttl = config.signed_url_expiration_minutes * 60
        self._cache: dict[str, tuple[str, float]] = {}
        self._lock = threading.Lock()

    def upload(self, item_id: str, data: bytes) -> str:
        path = f"wardrobe/{item_id}.webp"
        try:
            self._bucket.blob(path).upload_from_string(data, content_type="image/webp")
        except (GoogleAPIError, GoogleAuthError) as exc:
            logger.exception("Falha no upload de %s", path)
            raise StorageError("Não foi possível salvar a imagem.") from exc
        return path

    def delete(self, path: str) -> None:
        self._cache.pop(path, None)
        try:
            self._bucket.blob(path).delete()
        except NotFound:
            pass  # já removido: a operação é idempotente
        except (GoogleAPIError, GoogleAuthError) as exc:
            logger.exception("Falha ao apagar %s", path)
            raise StorageError("Não foi possível apagar a imagem.") from exc

    def signed_url(self, path: str) -> str:
        cached = self._cache.get(path)
        # Reaproveita enquanto restar metade da validade (evita chamadas ao IAM).
        if cached and cached[1] - time.time() > self._ttl / 2:
            return cached[0]
        try:
            url = self._bucket.blob(path).generate_signed_url(
                version="v4",
                method="GET",
                expiration=timedelta(seconds=self._ttl),
                **self._signing_args(),
            )
        except (GoogleAPIError, GoogleAuthError, AttributeError, ValueError) as exc:
            logger.exception("Falha ao assinar URL de %s", path)
            raise StorageError("Não foi possível gerar o link da imagem.") from exc
        self._cache[path] = (url, time.time() + self._ttl)
        return url

    def _signing_args(self) -> dict:
        creds = self._credentials
        if isinstance(creds, service_account.Credentials):
            return {"credentials": creds}  # chave JSON assina localmente
        with self._lock:
            if not creds.valid:
                creds.refresh(Request())
        email = self._signer_email or getattr(creds, "service_account_email", "")
        if not email or email == "default":
            raise StorageError("Defina GCS_SIGNING_SERVICE_ACCOUNT.", 500)
        return {"service_account_email": email, "access_token": creds.token}
