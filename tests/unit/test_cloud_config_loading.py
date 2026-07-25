import pytest

# Skips collection entirely if the `cloud` extra isn't installed, so a base
# `pip install -e .` + `pytest` never breaks on this file.
pytest.importorskip("authlib")

from omnifile.apps.api_cloud.main import create_app  # noqa: E402


def test_env_is_loaded_before_config_defaults_are_read(monkeypatch: pytest.MonkeyPatch) -> None:
    """Regression test for a live bug found during Milestone 1 verification:
    CloudConfig()'s fields read os.environ at construction time (dataclass
    default_factory). create_app() used to call load_local_env() only inside
    `lifespan` (which fires later, at ASGI startup) -- so the default
    CloudConfig() built at create_app()-call time always saw an empty
    environment, silently sending `client_id=None` to Google on every real
    request. Fixed by moving load_local_env() to the top of create_app(),
    before CloudConfig() is constructed. This test fails again if that
    ordering regresses.

    No CLOUD_DATABASE_URL/network needed: create_app() builds app.state.config
    synchronously without touching the database (that happens inside
    `lifespan`, never entered here).
    """
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)

    def fake_load_local_env() -> None:
        # Simulates what python-dotenv actually does: populate os.environ as
        # a side effect, before any config dataclass reads it.
        monkeypatch.setenv("GOOGLE_CLIENT_ID", "regression-test-client-id")

    monkeypatch.setattr("omnifile.apps.api_cloud.main.load_local_env", fake_load_local_env)

    app = create_app()

    assert app.state.config.google_client_id == "regression-test-client-id"
