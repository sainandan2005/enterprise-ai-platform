"""Domain exceptions mapped to stable API error codes (API spec section 13)."""


class PlatformError(Exception):
    code = "INTERNAL_SERVER_ERROR"
    status_code = 500

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class ValidationError(PlatformError):
    code = "VALIDATION_ERROR"
    status_code = 422


class AuthenticationFailed(PlatformError):
    code = "AUTHENTICATION_FAILED"
    status_code = 401


class AuthorizationFailed(PlatformError):
    code = "AUTHORIZATION_FAILED"
    status_code = 403


class DocumentNotFound(PlatformError):
    code = "DOCUMENT_NOT_FOUND"
    status_code = 404


class RetrievalFailed(PlatformError):
    code = "RETRIEVAL_FAILED"
    status_code = 502


class RerankingFailed(PlatformError):
    code = "RERANKING_FAILED"
    status_code = 502


class DatabaseError(PlatformError):
    code = "DATABASE_ERROR"
    status_code = 502


class GraphError(PlatformError):
    code = "GRAPH_ERROR"
    status_code = 502


class LLMError(PlatformError):
    code = "LLM_ERROR"
    status_code = 502
