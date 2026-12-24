"""Configuração central do combinAI, carregada de variáveis de ambiente."""

import os
from dataclasses import dataclass

from dotenv import load_dotenv

# Lê o .env em desenvolvimento. Variáveis já definidas no ambiente têm prioridade.
load_dotenv()


def _get_str(name: str, default: str = "") -> str:
    return os.getenv(name, "").strip() or default


def _get_int(name: str, default: int, minimum: int, maximum: int) -> int:
    raw = _get_str(name, str(default))
    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError(f"{name} deve ser um número inteiro (recebido: {raw!r}).") from None
    if not minimum <= value <= maximum:
        raise RuntimeError(f"{name} deve estar entre {minimum} e {maximum} (recebido: {value}).")
    return value


@dataclass(frozen=True)
class Config:
    # Segredos ficam fora do repr para não aparecerem em logs.
    app_api_key: str
    gemini_api_key: str
    gcp_project_id: str
    gcs_bucket_name: str
    gcs_signing_service_account: str
    gemini_model: str
    max_image_size: int
    image_quality: int
    signed_url_expiration_minutes: int
    max_upload_mb: int
    firestore_collection: str = "wardrobe_items"

    def __repr__(self) -> str:
        return (
            f"Config(project={self.gcp_project_id!r}, bucket={self.gcs_bucket_name!r}, "
            f"model={self.gemini_model!r})"
        )

    @property
    def max_upload_bytes(self) -> int:
        return self.max_upload_mb * 1024 * 1024

    def validate(self) -> None:
        """Falha cedo se faltar alguma variável obrigatória."""
        required = {
            "APP_API_KEY": self.app_api_key,
            "GEMINI_API_KEY": self.gemini_api_key,
            "GCP_PROJECT_ID": self.gcp_project_id,
            "GCS_BUCKET_NAME": self.gcs_bucket_name,
        }
        missing = [name for name, value in required.items() if not value]
        if missing:
            raise RuntimeError(f"Variáveis de ambiente ausentes: {', '.join(missing)}")
        if self.app_api_key == "change-me-to-a-strong-secret":
            raise RuntimeError("Troque o valor de exemplo de APP_API_KEY por um segredo forte.")


def load_config() -> Config:
    return Config(
        app_api_key=_get_str("APP_API_KEY"),
        gemini_api_key=_get_str("GEMINI_API_KEY"),
        gcp_project_id=_get_str("GCP_PROJECT_ID"),
        gcs_bucket_name=_get_str("GCS_BUCKET_NAME"),
        gcs_signing_service_account=_get_str("GCS_SIGNING_SERVICE_ACCOUNT"),
        gemini_model=_get_str("GEMINI_MODEL", "gemini-3.5-flash-lite"),
        max_image_size=_get_int("MAX_IMAGE_SIZE", 1024, 256, 4096),
        image_quality=_get_int("IMAGE_QUALITY", 80, 1, 100),
        # URLs assinadas V4 valem no máximo 7 dias (10080 minutos).
        signed_url_expiration_minutes=_get_int("SIGNED_URL_EXPIRATION_MINUTES", 60, 1, 10080),
        max_upload_mb=_get_int("MAX_UPLOAD_MB", 15, 1, 30),
    )


config = load_config()
