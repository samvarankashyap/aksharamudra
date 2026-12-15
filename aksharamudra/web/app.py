"""Application factory of the web interface.

Usage::

    from aksharamudra.web.app import create_app
    app = create_app(sample_path="chivari_adugu.md")
    app.run(port=5000)

or simply ``python run.py`` / ``python -m aksharamudra serve``.
"""

from __future__ import annotations

from pathlib import Path

from flask import Flask

from ..pipeline import Typesetter
from ..workspace.workspace import Workspace
from .api import ApiRoutes
from .manuscript_service import ManuscriptService
from .service import PreviewService, Sample

#: Largest request body accepted (a manuscript plus settings), in bytes.
MAX_REQUEST_BYTES = 24 * 1024 * 1024


def create_app(
    typesetter: Typesetter | None = None,
    sample_path: str | Path | None = None,
    manuscript_path: str | Path | None = None,
) -> Flask:
    """Build the Flask application.

    ``typesetter`` lets tests and embedders supply their own pipeline (for
    example one that reads fonts from another folder).

    ``manuscript_path`` names the Markdown file to *edit*: changes made in
    the browser are saved into it and its history is kept beside it (see
    :mod:`aksharamudra.workspace`).  ``sample_path`` names a file that is
    only *shown* on first load and never written; it is ignored when
    ``manuscript_path`` is given.
    """
    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = MAX_REQUEST_BYTES
    app.json.ensure_ascii = False  # send Telugu as Telugu, not as \u escapes
    service = PreviewService(typesetter, Sample.load(manuscript_path or sample_path))
    workspace = Workspace(manuscript_path) if manuscript_path else None
    manuscripts = ManuscriptService(service.typesetter, workspace)
    app.extensions["aksharamudra"] = service
    app.extensions["aksharamudra.manuscripts"] = manuscripts
    app.register_blueprint(ApiRoutes(service, manuscripts).blueprint())
    return app
