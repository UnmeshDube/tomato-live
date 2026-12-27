from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)


class Problem(HTTPException):
    def __init__(self, status: int, code: str, message: str):
        self.code = code
        super().__init__(status, message)


def install_errors(app: FastAPI) -> None:
    """Use the same public envelope even when parsing fails before the endpoint."""

    @app.middleware("http")
    async def request_id(request: Request, call_next: RequestResponseEndpoint) -> Response:
        request.state.rid = uuid4().hex
        response = await call_next(request)
        response.headers["X-Request-ID"] = request.state.rid
        return response

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> JSONResponse:
        code = exc.code if isinstance(exc, Problem) else "HTTP_ERROR"
        return JSONResponse(
            {
                "error": {
                    "code": code,
                    "message": str(exc.detail),
                    "details": {},
                    "request_id": request.state.rid,
                }
            },
            status_code=exc.status_code,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, exc: RequestValidationError) -> JSONResponse:
        for failure in exc.errors():
            if (
                failure["type"] == "missing"
                and str(failure["loc"][-1]).lower() == "idempotency-key"
            ):
                return await http_error(
                    request,
                    Problem(400, "IDEMPOTENCY_KEY_REQUIRED", "Supply an Idempotency-Key header."),
                )
        return await http_error(
            request, Problem(422, "INVALID_REQUEST", "Check the request fields.")
        )

    @app.exception_handler(SQLAlchemyError)
    async def database_error(request: Request, exc: SQLAlchemyError) -> JSONResponse:
        return await http_error(
            request, Problem(503, "DATABASE_ERROR", "Database operation unavailable.")
        )
