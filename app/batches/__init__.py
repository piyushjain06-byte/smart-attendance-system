from flask import Blueprint

batches = Blueprint("batches", __name__)

from . import routes  # noqa
