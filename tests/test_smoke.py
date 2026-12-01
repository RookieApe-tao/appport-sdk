import appport_sdk


def test_version_is_exposed() -> None:
    assert appport_sdk.__version__ == "0.1.0"


def test_public_api_is_importable() -> None:
    for name in ("tool", "ToolRegistry", "ToolDefinition", "ToolError", "invoke"):
        assert hasattr(appport_sdk, name)
