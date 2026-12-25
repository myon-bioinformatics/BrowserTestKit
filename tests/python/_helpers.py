"""Shared helpers for Python BrowserTestKit tests."""
from __future__ import annotations

import contextlib
import functools
import threading
from http.server import ThreadingHTTPServer

import btk


def have_chrome() -> bool:
    try:
        btk.resolve_chromium()
        return True
    except FileNotFoundError:
        return False


@contextlib.contextmanager
def loopback(handler, **handler_kwargs):
    """Serve a request handler class quietly on 127.0.0.1 at a free port; yields the running server."""
    quiet = type(handler.__name__, (handler,), {"log_message": lambda self, *args: None})
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(quiet, **handler_kwargs))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)
