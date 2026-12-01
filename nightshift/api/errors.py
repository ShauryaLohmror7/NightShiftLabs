from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException

from nightshift.contracts import ErrorEnvelope, ValidationIssue


class Problem(Exception):
    def __init__(self, status: int, code: str, message: str, issues: tuple[ValidationIssue, ...] = ()):
        self.status = status
        self.envelope = ErrorEnvelope(code=code, message=message, issues=issues)

    def response(self):
        return JSONResponse(self.envelope.model_dump(mode="json"), status_code=self.status)


def unavailable(service: str):
    return Problem(503, "unavailable", f"{service} is unavailable.")


def conflict(message: str):
    return Problem(409, "conflict", message)


def register_errors(app: FastAPI):
    @app.exception_handler(Problem)
    async def problem(request: Request, error: Problem):
        return error.response()

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, error: RequestValidationError):
        return Problem(422, "invalid_payload", "The request does not match the endpoint schema.").response()

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, error: HTTPException):
        if error.status_code == 404:
            return Problem(404, "not_found", "The requested resource was not found.").response()
        return Problem(error.status_code, "http_error", "The request could not be served.").response()
