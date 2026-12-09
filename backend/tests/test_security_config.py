"""Startup guard: no default / short JWT secret outside dev/test; .env export helper."""
from __future__ import annotations

import os

import pytest

from app.core.config import (
    DEFAULT_JWT_SECRET,
    InsecureConfigError,
    Settings,
    check_security_config,
    load_env_file_into_environ,
)

STRONG = "x" * 48


@pytest.mark.parametrize("env", ["production", "staging", "PROD", ""])
@pytest.mark.parametrize("secret", [DEFAULT_JWT_SECRET, "short-secret"])
def test_non_dev_with_insecure_secret_refuses(env, secret):
    with pytest.raises(InsecureConfigError, match="Refusing to start"):
        check_security_config(Settings(environment=env, jwt_secret=secret))


@pytest.mark.parametrize("env", ["dev", "test", "DEV"])
def test_dev_with_default_secret_only_warns(env):
    warnings: list[str] = []
    check_security_config(Settings(environment=env, jwt_secret=DEFAULT_JWT_SECRET), warn=warnings.append)
    assert len(warnings) == 1 and "development default" in warnings[0]


def test_strong_secret_is_fine_everywhere():
    warnings: list[str] = []
    for env in ("production", "dev"):
        check_security_config(Settings(environment=env, jwt_secret=STRONG), warn=warnings.append)
    assert warnings == []


async def test_api_lifespan_refuses_to_start_in_production(monkeypatch):
    from app.core.config import get_settings
    from app.main import create_app

    app = create_app(run_startup=False)
    monkeypatch.setattr(get_settings(), "environment", "production")
    monkeypatch.setattr(get_settings(), "jwt_secret", DEFAULT_JWT_SECRET)
    with pytest.raises(InsecureConfigError):
        async with app.router.lifespan_context(app):
            pass
    # with a strong secret the same app starts
    monkeypatch.setattr(get_settings(), "jwt_secret", STRONG)
    async with app.router.lifespan_context(app):
        pass


async def test_worker_refuses_to_start_in_production(monkeypatch):
    from app import worker
    from app.core.config import get_settings

    called = {"bootstrap": False}

    async def fake_bootstrap() -> dict[str, object]:
        called["bootstrap"] = True
        return {}

    monkeypatch.setattr(worker, "bootstrap_ml_data", fake_bootstrap)
    monkeypatch.setattr(get_settings(), "environment", "production")
    monkeypatch.setattr(get_settings(), "jwt_secret", DEFAULT_JWT_SECRET)
    with pytest.raises(InsecureConfigError):
        await worker.main()
    assert called["bootstrap"] is False   # refused before touching DB/ML


def test_env_file_export_does_not_override(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text('# comment\nIDOC_T_A=1\nexport IDOC_T_B="two words"\nIDOC_T_C=\'q\'\nIDOC_T_KEEP=file\nnot a line\n',
                 encoding="utf-8")
    monkeypatch.setenv("IDOC_T_KEEP", "real-env")
    for k in ("IDOC_T_A", "IDOC_T_B", "IDOC_T_C"):
        monkeypatch.delenv(k, raising=False)
    assert load_env_file_into_environ(f) == 3
    assert (os.environ["IDOC_T_A"], os.environ["IDOC_T_B"], os.environ["IDOC_T_C"]) == ("1", "two words", "q")
    assert os.environ["IDOC_T_KEEP"] == "real-env"
    for k in ("IDOC_T_A", "IDOC_T_B", "IDOC_T_C"):
        monkeypatch.delenv(k, raising=False)
    assert load_env_file_into_environ(tmp_path / "missing.env") == 0
