from flask import Blueprint

api_bp = Blueprint("api", __name__, url_prefix="/api")

from . import routes  # noqa: E402,F401

from . import auth  # noqa: E402,F401

from . import saved_events  # noqa: E402,F401
from . import clubs  # noqa: E402,F401
from . import stats  # noqa: E402,F401
