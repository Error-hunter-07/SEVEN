def test_background_model_settings_are_optional(monkeypatch):
    from GlobalHelpers import config

    values = {
        "DEFAULT_PERSIST_DIR": "./data/chroma",
        "DEFAULT_EMBEDDING_MODEL": "test-model",
        "DB_USER": "unused",
        "DB_PASSWORD": "unused",
        "DB_NAME": "unused",
        "LLM_MODEL": "main-model",
        "LLM_MODEL_PATH": "main.gguf",
        "LLM_CLI_PATH": "llama-server",
        "MMPROJ_PATH": "unused",
    }
    monkeypatch.setattr(config.os, "getenv", lambda key, default=None: values.get(key, default))

    settings = config._load_settings()

    assert settings.background_llm_model_path == ""
    assert settings.background_llm_cli_path == ""
    assert settings.background_llm_model == "main-model"
