"""Redimensionamento e compressão de imagens para WebP."""

import io

from PIL import Image, ImageOps, UnidentifiedImageError

from services import ServiceError

WEBP_MIME = "image/webp"
MAX_PIXELS = 50_000_000  # protege a memória do container


class InvalidImageError(ServiceError):
    status_code = 400


def compress_image(data: bytes, max_size: int = 1024, quality: int = 80) -> bytes:
    """Corrige a orientação, limita o maior lado e devolve bytes WebP."""
    if not data:
        raise InvalidImageError("Nenhuma imagem foi enviada.")
    try:
        with Image.open(io.BytesIO(data)) as original:
            if original.width * original.height > MAX_PIXELS:
                raise InvalidImageError("Imagem grande demais (máximo de 50 megapixels).")
            image = ImageOps.exif_transpose(original)
            # Mantém a transparência (fundo removido pelo rembg).
            has_alpha = image.has_transparency_data
            image = image.convert("RGBA" if has_alpha else "RGB")
            image.thumbnail((max_size, max_size), Image.Resampling.LANCZOS)
            output = io.BytesIO()
            image.save(output, "WEBP", quality=quality, method=4)
    except (UnidentifiedImageError, Image.DecompressionBombError, OSError) as exc:
        raise InvalidImageError("Arquivo inválido. Envie uma foto JPEG, PNG ou WebP.") from exc
    return output.getvalue()
