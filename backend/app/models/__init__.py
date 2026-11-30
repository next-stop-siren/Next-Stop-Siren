"""Register application models for schema initialization."""

from importlib import import_module


def register_models() -> None:
    """Import product models; repeated calls reuse the same metadata."""
    for module in (
        "user",
        "email_verification",
        "auth_identity",
        "refresh_session",
        "conversation",
        "quota",
        "chat_job",
    ):
        import_module(f"app.models.{module}")
