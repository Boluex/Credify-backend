import json
import logging
from datetime import UTC, datetime


class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        event = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "event": record.getMessage(),
        }
        for key in ("request_id", "method", "route", "status", "duration_ms", "error_type"):
            value = getattr(record, key, None)
            if value is not None:
                event[key] = value
        # Intentionally omit exception strings, stack locals, headers, body and query.
        return json.dumps(event)


def configure_logging(level: str) -> None:
    logger = logging.getLogger("credify")
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    logger.handlers = [handler]
    logger.setLevel(level)
    logger.propagate = False
    # SQL and connection diagnostics can contain submitted values or credentials.
    for name in ("sqlalchemy.engine", "sqlalchemy.pool", "httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
