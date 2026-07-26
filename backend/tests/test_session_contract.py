from app.main import create_app


def test_session_routes_match_the_milestone_public_contract():
    paths = create_app().openapi()["paths"]

    assert set(paths) >= {
        "/api/v1/sessions",
        "/api/v1/sessions/{session_id}",
        "/api/v1/sessions/{session_id}/messages",
    }
    assert set(paths["/api/v1/sessions"]) >= {"get", "post"}
    assert set(paths["/api/v1/sessions/{session_id}"]) >= {"patch", "delete"}
    assert set(paths["/api/v1/sessions/{session_id}/messages"]) >= {"get"}


def test_message_write_route_remains_reserved_for_the_agent_milestone():
    operations = create_app().openapi()["paths"][
        "/api/v1/sessions/{session_id}/messages"
    ]

    assert "post" not in operations
