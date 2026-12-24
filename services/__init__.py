"""Camada de serviços do combinAI."""


class ServiceError(Exception):
    """Erro esperado; o app.py devolve a mensagem com o status_code."""

    status_code = 502

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        if status_code:
            self.status_code = status_code
