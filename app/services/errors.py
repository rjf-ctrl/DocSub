class ServiceError(Exception):
    """Base for expected business-rule failures. Routes map these to HTTP codes."""


class NotFound(ServiceError):
    pass


class InvalidTransition(ServiceError):
    pass


class ValidationError(ServiceError):
    pass


class Conflict(ServiceError):
    pass


class Forbidden(ServiceError):
    pass
