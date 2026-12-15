"""The HTTP layer: routes that decode requests and encode responses.

==================================  ===========================================
``GET  /``                          the application page
``GET  /api/bootstrap``             schema, defaults, presets, fonts, sample
``POST /api/preview``               PDF bytes; statistics in ``X-Typeset-Info``
``POST /api/export/<kind>``         download: ``pdf``, ``idml`` or ``package``
``POST /api/settings/preset``       settings switched to a page-size preset
``POST /api/aksharas``              akshara segmentation of a text
``POST /api/fonts/rescan``          reload the fonts folder
``GET  /api/jobs/<key>/pages/<n>``  where the text lies on a previewed page
``POST /api/selection/describe``    formatting of a selection
``POST /api/selection/format``      set or clear formatting for a selection
``POST /api/local-changes``         list the local (per-selection) changes
==================================  ===========================================

Every ``POST`` takes a JSON object.  Errors come back as
``{"error": "..."}`` with status 400 (bad request), 422 (the book cannot be
typeset with these settings) or 500 (a bug).
"""

from __future__ import annotations

import io
import json
import logging

from flask import Blueprint, Response, jsonify, render_template, request, send_file

from .. import __version__
from ..errors import SettingsError, TypesetError
from .manuscript_api import ManuscriptRoutes
from .manuscript_service import ManuscriptService
from .service import PreviewService

log = logging.getLogger(__name__)

#: Response header that carries the preview statistics (ASCII-only JSON).
INFO_HEADER = "X-Typeset-Info"


class ApiRoutes:
    """Binds the routes of the application to a :class:`PreviewService`."""

    def __init__(self, service: PreviewService, manuscripts: ManuscriptService | None = None) -> None:
        """Remember the services the routes delegate to."""
        self.service = service
        self.manuscripts = manuscripts or ManuscriptService(service.typesetter)

    def blueprint(self) -> Blueprint:
        """Return a Flask blueprint with all routes and error handlers."""
        routes = Blueprint("aksharamudra", __name__)
        routes.add_url_rule("/", view_func=self.index)
        routes.add_url_rule("/api/bootstrap", view_func=self.bootstrap)
        routes.add_url_rule("/api/preview", view_func=self.preview, methods=["POST"])
        routes.add_url_rule("/api/export/<kind>", view_func=self.export, methods=["POST"])
        routes.add_url_rule("/api/settings/preset", view_func=self.preset, methods=["POST"])
        routes.add_url_rule("/api/aksharas", view_func=self.aksharas, methods=["POST"])
        routes.add_url_rule("/api/fonts/rescan", view_func=self.rescan_fonts, methods=["POST"])
        routes.add_url_rule("/api/jobs/<key>/pages/<int:page>", view_func=self.page_map)
        routes.add_url_rule("/api/selection/describe", view_func=self.describe_selection, methods=["POST"])
        routes.add_url_rule("/api/selection/format", view_func=self.format_selection, methods=["POST"])
        routes.add_url_rule("/api/local-changes", view_func=self.local_changes, methods=["POST"])
        routes.register_error_handler(SettingsError, self._bad_request)
        routes.register_error_handler(TypesetError, self._cannot_typeset)
        routes.register_error_handler(Exception, self._bug)
        ManuscriptRoutes(self.manuscripts).register(routes)
        # Unknown addresses and wrong methods never reach a route, so these
        # two are registered for the whole application.
        routes.app_errorhandler(404)(self._no_such_address)
        routes.app_errorhandler(405)(self._no_such_address)
        return routes

    # -------------------------------------------------------------------- routes

    def index(self) -> str:
        """Serve the single page of the application."""
        return render_template("index.html", version=__version__)

    def bootstrap(self) -> Response:
        """Send everything the page needs to build its settings panel."""
        data = self.service.bootstrap()
        # The manuscript file being edited (None when started without one).
        data["workspace"] = self.manuscripts.describe()
        return jsonify(data)

    def preview(self) -> Response:
        """Typeset the posted manuscript and send the PDF."""
        body = self._body()
        result = self.service.preview(body.get("markdown", ""), body.get("settings"))
        response = Response(result.pdf, mimetype="application/pdf")
        # ensure_ascii keeps Telugu messages legal inside an HTTP header.
        response.headers[INFO_HEADER] = json.dumps(result.info, ensure_ascii=True, separators=(",", ":"))
        response.headers["Cache-Control"] = "no-store"
        return response

    def export(self, kind: str) -> Response:
        """Send the book as a file download."""
        body = self._body()
        result = self.service.export(kind, body.get("markdown", ""), body.get("settings"), body.get("name"))
        response = send_file(
            io.BytesIO(result.data), mimetype=result.mimetype, as_attachment=True, download_name=result.filename
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    def preset(self) -> Response:
        """Switch the posted settings to another page size."""
        body = self._body()
        preset = body.get("preset")
        if not isinstance(preset, str) or not preset:
            raise SettingsError("Name the page size to switch to.")
        return jsonify(
            self.service.apply_preset(
                body.get("settings"),
                preset,
                margins=bool(body.get("margins", True)),
                type_size=bool(body.get("type_size", False)),
            )
        )

    def aksharas(self) -> Response:
        """Cut the posted text into aksharas."""
        body = self._body()
        final_virama = body.get("final_virama", "separate")
        if final_virama not in ("separate", "attach"):
            raise SettingsError("final_virama must be 'separate' or 'attach'.")
        return jsonify(self.service.aksharas(body.get("text", ""), final_virama))

    def rescan_fonts(self) -> Response:
        """Reload the fonts folder."""
        return jsonify(self.service.rescan_fonts())

    def page_map(self, key: str, page: int):
        """Send where the text lies on one page, for selecting it in the preview."""
        result = self.service.page_map(key, page)
        if result is None:
            return jsonify({"error": "That preview is no longer available; a new one is needed."}), 404
        return jsonify(result)

    def describe_selection(self) -> Response:
        """Report the formatting of the selected text and paragraphs."""
        body = self._body()
        return jsonify(self.service.describe_selection(body.get("markdown", ""), body.get("settings"), body.get("ranges")))

    def format_selection(self) -> Response:
        """Set or clear formatting for the selection only."""
        body = self._body()
        return jsonify(
            self.service.format_selection(
                body.get("markdown", ""), body.get("settings"), body.get("scope", ""), body.get("ranges"), body.get("values")
            )
        )

    def local_changes(self) -> Response:
        """List the local changes of the posted settings."""
        body = self._body()
        return jsonify(self.service.local_changes(body.get("markdown", ""), body.get("settings")))

    # ------------------------------------------------------------------ internal

    @staticmethod
    def _body() -> dict:
        """Return the JSON object of the request."""
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise SettingsError("Send a JSON object.")
        return body

    @staticmethod
    def _bad_request(error: Exception):
        """The request itself is wrong."""
        return jsonify({"error": str(error)}), 400

    @staticmethod
    def _cannot_typeset(error: Exception):
        """The request is well formed but the book cannot be made from it."""
        return jsonify({"error": str(error)}), 422

    @staticmethod
    def _no_such_address(error):
        """Unknown address or method: JSON for the API, the usual page otherwise."""
        if request.path.startswith("/api/"):
            return jsonify({"error": error.description}), error.code
        return error

    @staticmethod
    def _bug(error: Exception):
        """Anything unexpected: log it and say so without leaking internals."""
        from werkzeug.exceptions import HTTPException

        if isinstance(error, HTTPException):
            return jsonify({"error": error.description}), error.code or 500
        log.exception("Unexpected error while handling %s", request.path)
        return jsonify({"error": f"Internal error ({type(error).__name__}). See the server log."}), 500
