from flask_cors import CORS
from flask_limiter import Limiter
from flask_sqlalchemy import SQLAlchemy

from app.security import client_ip

db = SQLAlchemy()
cors = CORS()
limiter = Limiter(key_func=client_ip)
