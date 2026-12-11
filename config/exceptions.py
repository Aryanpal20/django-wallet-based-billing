from rest_framework.exceptions import APIException
from rest_framework.response import Response
from rest_framework.views import exception_handler


class DomainError(APIException):
    status_code = 400
    default_code = "invalid_request"

    def __init__(self, message, code="invalid_request", status_code=400):
        self.status_code = status_code
        self.default_code = code
        super().__init__(detail=message, code=code)


def api_exception_handler(exc, context):
    if isinstance(exc, DomainError):
        return Response({"error": {"code": exc.default_code, "message": str(exc.detail)}}, status=exc.status_code)
    response = exception_handler(exc, context)
    if response is not None:
        response.data = {"error": {"code": "request_error", "details": response.data}}
    return response
