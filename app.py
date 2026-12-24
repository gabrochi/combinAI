"""combinAI: rotas Flask e autenticação por X-API-Key."""

import hmac
import logging
from functools import wraps

from flask import Flask, jsonify, render_template, request
from werkzeug.exceptions import HTTPException

from config import config
from services import ServiceError
from services.db_service import DbService
from services.gemini_service import (CATEGORIAS, OCASIOES, GeminiService,
                                     missing_categories)
from services.image_service import compress_image
from services.storage_service import StorageService

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

config.validate()
app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = config.max_upload_bytes
app.json.ensure_ascii = False

db = DbService(config)
storage = StorageService(config)
gemini = GeminiService(config)


def require_api_key(view):
    @wraps(view)
    def wrapper(*args, **kwargs):
        sent = request.headers.get("X-API-Key", "")
        if not hmac.compare_digest(sent.encode(), config.app_api_key.encode()):
            return jsonify(erro="Chave de API inválida ou ausente."), 401
        return view(*args, **kwargs)
    return wrapper


def read_image() -> bytes:
    file = request.files.get("image")
    if file is None:
        raise ServiceError("Envie a foto no campo 'image'.", 400)
    return compress_image(file.read(), config.max_image_size, config.image_quality)


def with_url(item: dict) -> dict:
    """Uma falha ao assinar não derruba a resposta: o item vai sem imagem."""
    try:
        url = storage.signed_url(item["storage_path"])
    except (ServiceError, KeyError):
        url = None
    return {**item, "image_url": url}


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/wardrobe/items")
@require_api_key
def create_item():
    image = read_image()
    metadata = gemini.extract_metadata(image)
    item_id = db.new_id()
    path = storage.upload(item_id, image)
    try:
        item = db.create(item_id, {**metadata, "storage_path": path})
    except ServiceError:
        storage.delete(path)  # evita imagem órfã
        raise
    return jsonify(with_url(item)), 201


@app.get("/api/wardrobe/items")
@require_api_key
def list_items():
    categoria = request.args.get("categoria") or None
    if categoria and categoria not in CATEGORIAS:
        raise ServiceError("Categoria inválida.", 400)
    return jsonify([with_url(item) for item in db.list(categoria=categoria)])


@app.delete("/api/wardrobe/items/<item_id>")
@require_api_key
def delete_item(item_id):
    item = db.get(item_id)
    if item is None:
        raise ServiceError("Item não encontrado.", 404)
    if item.get("storage_path"):
        storage.delete(item["storage_path"])
    db.delete(item_id)
    return "", 204


@app.post("/api/match")
@require_api_key
def match():
    ocasiao = request.form.get("ocasiao") or "casual"
    if ocasiao not in OCASIOES:
        raise ServiceError("Ocasião inválida.", 400)
    target = gemini.extract_metadata(read_image())
    items = db.list(exclude=target["categoria"])
    missing = missing_categories(target["categoria"], items)

    if missing:
        suggestion = gemini.suggest_missing(target, missing)
        return jsonify(tipo="fallback", peca_alvo=target,
                       categorias_faltantes=missing, **suggestion)

    result = gemini.match_outfits(target, items, ocasiao)
    by_id = {item["id"]: item for item in items}
    for look in result["looks"]:
        look["itens"] = [with_url(by_id[i]) for i in look.pop("item_ids")]
    return jsonify(tipo="looks", peca_alvo=target, **result)


@app.errorhandler(ServiceError)
def handle_service_error(error):
    return jsonify(erro=error.message), error.status_code


@app.errorhandler(HTTPException)
def handle_http_error(error):
    message = (f"Arquivo maior que {config.max_upload_mb} MB."
               if error.code == 413 else error.description)
    return jsonify(erro=message), error.code


@app.errorhandler(Exception)
def handle_unexpected_error(error):
    logger.exception("Erro não tratado")
    return jsonify(erro="Erro interno."), 500


@app.after_request
def no_cache_api(response):
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


if __name__ == "__main__":
    app.run(host="127.0.0.1", port=8080)
