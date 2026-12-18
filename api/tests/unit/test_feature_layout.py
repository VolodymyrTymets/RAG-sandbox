"""The layout of services, models and schemas: feature folders, with only the cross-cutting modules outside them.

ADR-119 and `.claude/rules/api-project-structure.md`. A new feature folder is added to `FEATURES` in the same change.
"""

import importlib
import pkgutil

import pytest

FEATURES = {"auth", "chat", "embedding", "eval", "files", "retrievals"}
TOP_LEVEL_MODULES = {
    "app.services": {"health"},
    "app.models": {"system"},
    "app.schemas": {"health"},
}


@pytest.mark.parametrize(("package", "modules"), TOP_LEVEL_MODULES.items())
def test_a_package_holds_the_feature_folders_and_its_cross_cutting_modules(
    package: str, modules: set[str]
) -> None:
    entries = list(pkgutil.iter_modules(importlib.import_module(package).__path__))

    assert {entry.name for entry in entries if entry.ispkg} == FEATURES
    assert {entry.name for entry in entries if not entry.ispkg} == modules


@pytest.mark.parametrize(
    "module",
    [
        info.name
        for package in TOP_LEVEL_MODULES
        for info in pkgutil.walk_packages(
            importlib.import_module(package).__path__, f"{package}."
        )
    ],
)
def test_every_module_in_these_packages_imports(module: str) -> None:
    assert importlib.import_module(module).__name__ == module
