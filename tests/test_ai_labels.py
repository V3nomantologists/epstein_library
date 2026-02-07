import pytest

import app


def test_ai_label_raises_without_key(monkeypatch):
    # Ensure label generation requires an API key (we monkeypatch key lookup to None)
    monkeypatch.setattr(app, "get_openai_key", lambda: None)
    with pytest.raises(RuntimeError):
        app.ai_label_cached(123, "This is some document content.")
