import pytest


@pytest.fixture(autouse=True)
def no_keychain(monkeypatch):
    """Tests never read or write the real OS keychain or ambient cloud env vars."""
    from demolab import config

    def blocked():
        raise RuntimeError("keychain disabled in tests")
    monkeypatch.setattr(config, "_kr", blocked)
    for var in (
        "GOOGLE_GENAI_USE_VERTEXAI",
        "GOOGLE_CLOUD_PROJECT",
        "GOOGLE_CLOUD_LOCATION",
        "GOOGLE_CLOUD_REGION",
        "DEMOLAB_VOICE",
        "DEMOLAB_FAKE_NO_ADC",
    ):
        monkeypatch.delenv(var, raising=False)
