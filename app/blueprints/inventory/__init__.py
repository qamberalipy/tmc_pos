from flask import Blueprint

inventory_bp = Blueprint(
    "inventory",
    __name__,
    template_folder="templates",
    static_folder="static",
    static_url_path="/static",
)

from . import routes  # noqa: E402, F401
