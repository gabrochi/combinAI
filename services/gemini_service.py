"""Extração de metadados e montagem de looks com o Gemini."""

import json
import logging

import httpx
from google import genai
from google.genai import errors, types

from services import ServiceError

logger = logging.getLogger(__name__)

CATEGORIAS = ("calcado", "parte_de_baixo", "parte_de_cima", "terceira_peca", "acessorio")
OCASIOES = ("casual", "work", "night_out")
ESTAMPAS = ("lisa", "listrada", "xadrez", "estampada", "colorblock")
CAIMENTOS = ("slim", "reto", "oversized", "boxy", "regular", "nao_se_aplica")
_ESSENCIAIS = ("parte_de_cima", "parte_de_baixo", "calcado")
_CAMPOS_MATCH = ("id", "nome_curto", "categoria", "subtipo", "cores_principais",
                 "cores_detalhe", "estilo", "estampa", "caimento")

PROMPT_METADADOS = """Você é um especialista em moda e catalogação de guarda-roupa.
Analise a imagem da peça de roupa ou calçado e retorne APENAS um JSON válido seguindo exatamente este formato:

{
  "nome_curto": "ex: Tênis adidas Samba OG verde",
  "categoria": "calcado | parte_de_baixo | parte_de_cima | terceira_peca | acessorio",
  "subtipo": "ex: tenis casual, calca chino, camiseta basica, jaqueta jeans",
  "cores_principais": ["lista de cores dominantes em portugues"],
  "cores_detalhe": ["lista de cores secundarias como listras, solado, estampa"],
  "estilo": ["casual", "streetwear", "esportivo", "alfaiataria", "vintage"],
  "estampa": "lisa | listrada | xadrez | estampada | colorblock",
  "caimento": "slim | reto | oversized | boxy | regular | nao_se_aplica",
  "notas_combinacao": "1 frase curta explicando como essa peça funciona em looks"
}

Se a imagem não contiver uma peça de roupa ou calçado legível, retorne {"erro": "peca_nao_identificada"}."""

PROMPT_LOOKS = """Você é um consultor de estilo pessoal.
O usuário enviou uma peça-alvo que ele quer usar agora e a lista das peças disponíveis no guarda-roupa dele (apenas IDs e metadados JSON).

Monte de 2 a 3 opções de looks completos e harmônicos usando a peça-alvo + APENAS peças presentes na lista fornecida.
Considere:
- Harmonia e contraste de cores (neutros, tons terrosos, análogos ou complementares).
- Coerência de estilo e ocasião informada: {ocasiao}.
- Proporção e caimento entre parte de cima, parte de baixo e calçado.

Retorne APENAS um JSON válido no formato:
{
  "peca_alvo_resumo": "breve descrição da peça enviada",
  "looks": [
    {
      "titulo": "ex: Casual Urbano Neutro",
      "item_ids": ["id_1", "id_2"],
      "explicacao": "por que essas cores, estilos e caimentos funcionam juntos"
    }
  ]
}"""

PROMPT_FALLBACK = """Você é um consultor de estilo pessoal.
O usuário enviou os dados de uma peça-alvo, mas ainda não tem peças suficientes cadastradas nas outras categorias ({categorias_faltantes}).

Retorne APENAS um JSON válido sugerindo quais tipos de peça e cores ele deveria cadastrar/usar para combinar bem com a peça-alvo:
{
  "aviso": "Você ainda não tem peças suficientes nas categorias: {categorias_faltantes}.",
  "sugestoes_cores": ["lista de cores que combinam"],
  "sugestoes_pecas": ["lista de 3 a 5 peças ideais com justificativa curta"]
}"""


class GeminiError(ServiceError):
    pass


class PecaNaoIdentificadaError(ServiceError):
    status_code = 400


def missing_categories(target_categoria: str, items: list[dict]) -> list[str]:
    """Categorias essenciais que faltam para completar um look."""
    owned = {item.get("categoria") for item in items}
    return [c for c in _ESSENCIAIS if c != target_categoria and c not in owned]


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _texts(value) -> list[str]:
    return [_text(v) for v in value if _text(v)] if isinstance(value, list) else []


class GeminiService:
    def __init__(self, config):
        self._model = config.gemini_model
        self._client = genai.Client(
            api_key=config.gemini_api_key,
            http_options=types.HttpOptions(
                timeout=45_000,  # milissegundos
                retry_options=types.HttpRetryOptions(attempts=2),
            ),
        )

    def extract_metadata(self, image: bytes) -> dict:
        part = types.Part.from_bytes(data=image, mime_type="image/webp")
        data = self._generate(PROMPT_METADADOS, [part])
        if data.get("erro"):
            raise PecaNaoIdentificadaError("peca_nao_identificada")
        categoria = data.get("categoria")
        nome = _text(data.get("nome_curto"))
        if categoria not in CATEGORIAS or not nome:
            raise GeminiError("A IA devolveu dados incompletos. Tente novamente.")
        estampa, caimento = data.get("estampa"), data.get("caimento")
        return {
            "nome_curto": nome,
            "categoria": categoria,
            "subtipo": _text(data.get("subtipo")),
            "cores_principais": _texts(data.get("cores_principais")),
            "cores_detalhe": _texts(data.get("cores_detalhe")),
            "estilo": _texts(data.get("estilo")),
            "estampa": estampa if estampa in ESTAMPAS else "lisa",
            "caimento": caimento if caimento in CAIMENTOS else "nao_se_aplica",
            "notas_combinacao": _text(data.get("notas_combinacao")),
        }

    def match_outfits(self, target: dict, items: list[dict], ocasiao: str = "casual") -> dict:
        """Chame somente quando missing_categories() devolver lista vazia."""
        ocasiao = ocasiao if ocasiao in OCASIOES else "casual"
        by_id = {item["id"]: item for item in items}
        wardrobe = [{k: i.get(k) for k in _CAMPOS_MATCH} for i in items]
        data = self._generate(
            PROMPT_LOOKS.replace("{ocasiao}", ocasiao),
            [self._json("PEÇA-ALVO", target), self._json("GUARDA-ROUPA", wardrobe)],
        )
        required = set(_ESSENCIAIS) - {target["categoria"]}
        looks = []
        raw = data.get("looks")
        for look in raw if isinstance(raw, list) else []:
            if not isinstance(look, dict):
                continue
            ids = list(dict.fromkeys(i for i in _texts(look.get("item_ids")) if i in by_id))
            cats = [by_id[i]["categoria"] for i in ids]
            # Só acessórios podem repetir; a categoria da peça-alvo não entra.
            unique = [c for c in cats if c != "acessorio"]
            if (required <= set(cats) and len(unique) == len(set(unique))
                    and target["categoria"] not in unique):
                looks.append({
                    "titulo": _text(look.get("titulo")) or "Look",
                    "item_ids": ids,
                    "explicacao": _text(look.get("explicacao")),
                })
        if not looks:
            raise GeminiError("A IA não montou um look válido. Tente novamente.")
        return {"peca_alvo_resumo": _text(data.get("peca_alvo_resumo")), "looks": looks[:3]}

    def suggest_missing(self, target: dict, missing: list[str]) -> dict:
        data = self._generate(
            PROMPT_FALLBACK.replace("{categorias_faltantes}", ", ".join(missing)),
            [self._json("PEÇA-ALVO", target)],
        )
        return {
            "aviso": _text(data.get("aviso")),
            "sugestoes_cores": _texts(data.get("sugestoes_cores")),
            "sugestoes_pecas": _texts(data.get("sugestoes_pecas")),
        }

    @staticmethod
    def _json(label: str, value) -> str:
        return f"{label}:\n{json.dumps(value, ensure_ascii=False)}"

    def _generate(self, prompt: str, contents: list) -> dict:
        try:
            response = self._client.models.generate_content(
                model=self._model,
                contents=contents,
                config=types.GenerateContentConfig(
                    system_instruction=prompt,
                    response_mime_type="application/json",
                ),
            )
            data = json.loads(response.text or "")
        except errors.APIError as exc:
            logger.exception("Erro da API Gemini")
            if exc.code == 429:
                raise GeminiError("Limite de uso da IA atingido. Tente mais tarde.", 429) from exc
            raise GeminiError("A IA está indisponível no momento.") from exc
        except httpx.HTTPError as exc:
            logger.exception("Falha de rede ao chamar o Gemini")
            raise GeminiError("A IA demorou demais ou não respondeu.", 504) from exc
        except ValueError as exc:
            raise GeminiError("A IA devolveu uma resposta inválida.") from exc
        if not isinstance(data, dict):
            raise GeminiError("A IA devolveu uma resposta inválida.")
        return data
