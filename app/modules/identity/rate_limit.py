import hashlib

from redis import Redis
from redis.exceptions import RedisError

from app.core.config import Settings
from app.core.errors import ApplicationError

COUNT_WITH_EXPIRY = """
local count = redis.call('INCR', KEYS[1])
if count == 1 or redis.call('TTL', KEYS[1]) < 0 then
    redis.call('EXPIRE', KEYS[1], ARGV[1])
end
return count
"""


def enforce_auth_rate_limit(
    redis: Redis,
    settings: Settings,
    *,
    action: str,
    peer: str,
    contact: str,
) -> None:
    keys = [
        ("peer", peer, settings.auth_ip_attempts),
        ("contact", contact, settings.auth_contact_attempts),
    ]
    try:
        for kind, value, maximum in keys:
            digest = hashlib.sha256(value.encode()).hexdigest()
            key = f"credify:auth:{action}:{kind}:{digest}"
            count = redis.eval(COUNT_WITH_EXPIRY, 1, key, settings.auth_rate_window_seconds)
            if count > maximum:
                raise ApplicationError("rate_limited", "Please wait before trying again.", 429)
    except RedisError:
        raise ApplicationError(
            "authentication_unavailable", "Authentication is temporarily unavailable.", 503
        ) from None
