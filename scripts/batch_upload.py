"""Cadastra em lote as fotos de uma pasta: rembg -> WebP -> Gemini -> GCS -> Firestore.

Uso: python scripts/batch_upload.py ./fotos [--dry-run] [--sem-rembg]
"""

import argparse
import hashlib
import io
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from PIL import Image, ImageOps  # noqa: E402

from config import config  # noqa: E402
from services import ServiceError  # noqa: E402
from services.db_service import DbService  # noqa: E402
from services.gemini_service import GeminiService  # noqa: E402
from services.image_service import compress_image  # noqa: E402
from services.storage_service import StorageService  # noqa: E402

EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}


def remove_background(data: bytes, session) -> bytes:
    from rembg import remove

    with Image.open(io.BytesIO(data)) as original:
        image = ImageOps.exif_transpose(original).convert("RGB")
    image.thumbnail((2048, 2048))  # acelera o rembg
    output = io.BytesIO()
    remove(image, session=session).save(output, "PNG")
    return output.getvalue()


def extract_with_retry(gemini: GeminiService, image: bytes) -> dict:
    try:
        return gemini.extract_metadata(image)
    except ServiceError as exc:
        if exc.status_code != 429:
            raise
        print("  limite da IA atingido, aguardando 60s...")
        time.sleep(60)
        return gemini.extract_metadata(image)


def main() -> int:
    parser = argparse.ArgumentParser(description="Upload em lote para o combinAI")
    parser.add_argument("pasta", type=Path)
    parser.add_argument("--dry-run", action="store_true",
                        help="só gera os .webp em <pasta>/processadas, sem enviar")
    parser.add_argument("--sem-rembg", action="store_true")
    parser.add_argument("--pausa", type=float, default=6.0,
                        help="segundos entre chamadas à IA (padrão: 6)")
    args = parser.parse_args()

    if not args.pasta.is_dir():
        parser.error(f"pasta não encontrada: {args.pasta}")
    files = sorted(f for f in args.pasta.iterdir() if f.suffix.lower() in EXTENSIONS)
    if not files:
        print("Nenhuma imagem JPEG, PNG ou WebP encontrada.")
        return 0

    session = None
    if not args.sem_rembg:
        from rembg import new_session
        session = new_session("u2net")  # baixa o modelo na primeira execução

    if args.dry_run:
        preview = args.pasta / "processadas"
        preview.mkdir(exist_ok=True)
    else:
        config.validate()
        db, storage, gemini = DbService(config), StorageService(config), GeminiService(config)

    failures = 0
    for number, file in enumerate(files, 1):
        print(f"[{number}/{len(files)}] {file.name}")
        try:
            data = file.read_bytes()
            # ID derivado do arquivo: rodar de novo não duplica a peça.
            item_id = hashlib.sha256(data).hexdigest()[:32]
            if not args.dry_run and db.get(item_id):
                print("  já cadastrada, pulando")
                continue
            if session:
                data = remove_background(data, session)
            image = compress_image(data, config.max_image_size, config.image_quality)

            if args.dry_run:
                (preview / f"{file.stem}.webp").write_bytes(image)
                print(f"  ok ({len(image) // 1024} KB)")
                continue

            metadata = extract_with_retry(gemini, image)
            path = storage.upload(item_id, image)
            try:
                db.create(item_id, {**metadata, "storage_path": path})
            except ServiceError:
                storage.delete(path)
                raise
            print(f"  ok: {metadata['nome_curto']} ({metadata['categoria']})")
            time.sleep(args.pausa)
        except Exception as exc:  # uma foto com erro não interrompe o lote
            failures += 1
            print(f"  ERRO: {exc}")

    print(f"Concluído. Falhas: {failures} de {len(files)}.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
