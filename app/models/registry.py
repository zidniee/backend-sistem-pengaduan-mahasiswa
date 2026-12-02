"""Centralized SQLAlchemy ORM model registration for Base.metadata and Alembic.

Calling `register_all_models()` loads every domain `models.py` module in
topological order so all ORM tables and string-based SQLAlchemy relationships
are explicitly registered on `app.models.base.Base.metadata` without circular
imports through `app.models.__init__`.
"""

from importlib import import_module
from types import ModuleType

MODEL_MODULES: tuple[str, ...] = (
    "app.modules.master.models",
    "app.modules.users.models",
    "app.modules.auth.models",
    "app.modules.rbac.models",
    "app.modules.aspirations.models",
    "app.modules.classification.models",
    "app.modules.workflow.models",
    "app.modules.advocacy.models",
)


def register_all_models() -> tuple[ModuleType, ...]:
    """Import all domain model modules to register every table on Base.metadata."""
    return tuple(import_module(module_path) for module_path in MODEL_MODULES)
