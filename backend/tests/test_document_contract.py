"""No-DB contract test for the document API's OpenAPI security wiring.

Reads are protected by the access cookie only; writes additionally require the
CSRF cookie and header, mirroring the sessions contract.
"""

from app.config import Settings
from app.main import create_app


READ_SECURITY = [{"AccessCookie": []}]
WRITE_SECURITY = [{"AccessCookie": [], "CsrfCookie": [], "CsrfHeader": []}]


def _paths() -> dict:
    app = create_app(Settings(database_url=None))
    return app.openapi()["paths"]


def test_document_collection_routes_declare_expected_security():
    paths = _paths()
    assert "/api/v1/documents" in paths
    collection = paths["/api/v1/documents"]
    assert collection["get"]["security"] == READ_SECURITY
    assert collection["post"]["security"] == WRITE_SECURITY


def test_document_item_routes_declare_expected_security():
    paths = _paths()

    item = paths["/api/v1/documents/{document_id}"]
    assert item["get"]["security"] == READ_SECURITY
    assert item["delete"]["security"] == WRITE_SECURITY

    original = paths["/api/v1/documents/{document_id}/original"]
    assert original["get"]["security"] == READ_SECURITY

    confirm = paths["/api/v1/documents/{document_id}/confirm"]
    assert confirm["post"]["security"] == WRITE_SECURITY
