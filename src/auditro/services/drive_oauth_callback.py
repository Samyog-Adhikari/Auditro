"""Loopback-only Google Drive OAuth callback receiver for desktop PKCE linking."""
from __future__ import annotations

import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from auditro.core.exceptions import GateError


class DriveOAuthCallbackReceiver:
    """Capture one state-checked OAuth authorization code on the local loopback port."""

    def __init__(self, redirect_uri: str, expected_state: str) -> None:
        parsed = urlsplit(redirect_uri)
        if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
            raise GateError(
                "Google Drive OAuth must use a loopback callback URI.", code="DRIVE_OAUTH_CONFIG"
            )
        if parsed.port is None or not parsed.path.startswith("/"):
            raise GateError(
                "Google Drive OAuth callback URI is incomplete.", code="DRIVE_OAUTH_CONFIG"
            )
        self._path = parsed.path
        self._expected_state = expected_state
        self._event = threading.Event()
        self._code: str | None = None
        self._error: str | None = None
        receiver = self

        class _Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                request = urlsplit(self.path)
                values = parse_qs(request.query)
                if request.path != receiver._path:
                    self.send_error(404)
                    return
                state = values.get("state", [""])[0]
                if not secrets.compare_digest(state, receiver._expected_state):
                    receiver._complete(error="invalid_state")
                    self._respond(
                        400,
                        "Auditro could not verify the Google response. Return to the app.",
                    )
                    return
                code = values.get("code", [""])[0]
                if not code:
                    provider_error = values.get("error", [""])[0]
                    receiver._complete(error=provider_error or "authorization_code_missing")
                    self._respond(400, "Google Drive linking was not completed. Return to Auditro.")
                    return
                receiver._complete(code=code)
                self._respond(200, "Google Drive is linked. Return to Auditro.")

            def _respond(self, status: int, message: str) -> None:
                body = f"<!doctype html><title>Auditro</title><p>{message}</p>".encode()
                self.send_response(status)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, _format: str, *_args: object) -> None:
                return

        try:
            self._server = ThreadingHTTPServer((parsed.hostname, parsed.port), _Handler)
        except OSError as exc:
            raise GateError(
                "Auditro could not start the local Google sign-in callback.",
                code="DRIVE_OAUTH_CALLBACK",
            ) from exc
        self._server.daemon_threads = True
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def wait_for_code(self, timeout_s: int = 180) -> str:
        """Wait for a state-verified callback, then stop the loopback listener."""
        try:
            if not self._event.wait(timeout_s):
                raise GateError("Google Drive sign-in timed out.", code="DRIVE_OAUTH_TIMEOUT")
            if self._error is not None:
                raise GateError(
                    "Google Drive sign-in was not completed.", code="DRIVE_OAUTH_DENIED"
                )
            if not self._code:
                raise GateError(
                    "Google did not return an authorization code.",
                    code="DRIVE_OAUTH_CODE_MISSING",
                )
            return self._code
        finally:
            self.close()

    def close(self) -> None:
        """Stop the loopback HTTP server and release its port."""
        if self._thread.is_alive():
            self._server.shutdown()
            self._thread.join(timeout=1)
        self._server.server_close()

    def _complete(self, *, code: str | None = None, error: str | None = None) -> None:
        if self._event.is_set():
            return
        self._code = code
        self._error = error
        self._event.set()
