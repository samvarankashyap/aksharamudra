"""HTTP routes for editing the manuscript, saving it and its history.

==================================  ==========================================
``POST /api/paragraph/source``      the Markdown of one paragraph
``POST /api/paragraph/replace``     rewrite one paragraph
``GET  /api/workspace``             the manuscript file as it is on disk
``PUT  /api/workspace``             save the manuscript into its file
``GET  /api/versions``              the saved versions, newest first
``POST /api/versions``              save a version to keep
``GET  /api/versions/<n>``          one version with its text and settings
``PATCH /api/versions/<n>``         change a version's note
``POST /api/versions/<n>/diff``     compare a version with the present text
``POST /api/versions/<n>/restore``  bring a version back
==================================  ==========================================

A save that would overwrite changes made by another program is answered
with ``409`` and the file's present state, so the page can let the user
choose.
"""

from __future__ import annotations

from flask import Blueprint, Response, jsonify, request

from ..errors import FileConflictError, SettingsError, VersionNotFoundError, WorkspaceError
from .manuscript_service import ManuscriptService


class ManuscriptRoutes:
    """Adds the manuscript routes to a blueprint."""

    def __init__(self, service: ManuscriptService) -> None:
        """Serve ``service`` over HTTP."""
        self.service = service

    def register(self, routes: Blueprint) -> None:
        """Add the routes and their error handlers to ``routes``."""
        routes.add_url_rule("/api/paragraph/source", view_func=self.paragraph_source, methods=["POST"])
        routes.add_url_rule("/api/paragraph/replace", view_func=self.replace_paragraph, methods=["POST"])
        routes.add_url_rule("/api/workspace", view_func=self.state, methods=["GET"])
        routes.add_url_rule("/api/workspace", view_func=self.save, methods=["PUT"])
        routes.add_url_rule("/api/versions", view_func=self.versions, methods=["GET"])
        routes.add_url_rule("/api/versions", view_func=self.save_version, methods=["POST"])
        routes.add_url_rule("/api/versions/<int:number>", view_func=self.version, methods=["GET"])
        routes.add_url_rule("/api/versions/<int:number>", view_func=self.set_note, methods=["PATCH"])
        routes.add_url_rule("/api/versions/<int:number>/diff", view_func=self.diff, methods=["POST"])
        routes.add_url_rule("/api/versions/<int:number>/restore", view_func=self.restore, methods=["POST"])
        routes.register_error_handler(FileConflictError, self._conflict)
        routes.register_error_handler(VersionNotFoundError, self._not_found)
        routes.register_error_handler(WorkspaceError, self._cannot_store)

    # -------------------------------------------------------------------- routes

    def paragraph_source(self) -> Response:
        """Send the Markdown of one paragraph."""
        body = self._body()
        return jsonify(self.service.paragraph_source(body.get("markdown", ""), body.get("settings"), body.get("block")))

    def replace_paragraph(self) -> Response:
        """Rewrite one paragraph and send the new manuscript."""
        body = self._body()
        return jsonify(
            self.service.replace_paragraph(body.get("markdown", ""), body.get("settings"), body.get("block"), body.get("text"))
        )

    def state(self) -> Response:
        """Send the manuscript file as it is on disk."""
        return jsonify(self.service.state())

    def save(self) -> Response:
        """Save the manuscript into its file."""
        body = self._body()
        return jsonify(self.service.save(body.get("markdown", ""), body.get("settings"), body.get("base")))

    def versions(self) -> Response:
        """List the saved versions."""
        return jsonify(self.service.versions())

    def save_version(self) -> Response:
        """Save a version to keep."""
        body = self._body()
        return jsonify(
            self.service.save_version(body.get("markdown", ""), body.get("settings"), body.get("note", ""), body.get("base"))
        )

    def version(self, number: int) -> Response:
        """Send one version."""
        return jsonify(self.service.version(number))

    def set_note(self, number: int) -> Response:
        """Change a version's note."""
        return jsonify(self.service.set_note(number, self._body().get("note", "")))

    def diff(self, number: int) -> Response:
        """Compare a version with the posted manuscript."""
        return jsonify(self.service.diff(number, self._body().get("markdown", "")))

    def restore(self, number: int) -> Response:
        """Bring a version back."""
        body = self._body()
        return jsonify(self.service.restore(number, body.get("markdown"), body.get("settings")))

    # ------------------------------------------------------------------ internal

    @staticmethod
    def _body() -> dict:
        """Return the JSON object of the request."""
        body = request.get_json(silent=True)
        if not isinstance(body, dict):
            raise SettingsError("Send a JSON object.")
        return body

    @staticmethod
    def _conflict(error: FileConflictError):
        """The file changed on disk: send its present state with the refusal."""
        return jsonify({"error": str(error), "state": error.state}), 409

    @staticmethod
    def _not_found(error: Exception):
        """The version asked for does not exist."""
        return jsonify({"error": str(error)}), 404

    @staticmethod
    def _cannot_store(error: Exception):
        """The file or its history could not be read or written."""
        return jsonify({"error": str(error)}), 500
