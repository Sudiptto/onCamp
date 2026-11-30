import logging

from flask_cors import CORS
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()
cors = CORS()


def get_limiter():
    """Create a rate limiter with Redis support if configured, else use in-memory."""
    # In production, RATELIMIT_STORAGE_URI should be set to redis:// or similar
    # for shared rate limiting across replicas. Memory backend resets on restart.
    return Limiter(key_func=get_remote_address)


limiter = get_limiter()
