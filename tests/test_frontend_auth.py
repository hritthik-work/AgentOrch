from frontend.chainlit_app import authenticate


def test_local_auth_requires_configured_password(monkeypatch):
    monkeypatch.setenv("CHAINLIT_USERNAME", "local")
    monkeypatch.setenv("CHAINLIT_PASSWORD", "secret")
    assert authenticate("local", "secret").identifier == "local"
    assert authenticate("local", "wrong") is None
    assert authenticate("other", "secret") is None
    monkeypatch.setenv("CHAINLIT_PASSWORD", "")
    assert authenticate("local", "") is None
