"""The layout of services, models and schemas: feature folders, with only the cross-cutting modules outside them.

ADR-119 and `.claude/rules/api-project-structure.md`. A new feature folder is added to `FEATURES` in the same change.
"""

import importlib
import pathlib
import pkgutil

import pytest

FEATURES = {"auth", "chat", "embedding", "eval", "files", "retrievals"}
# RAG-7.5 (ADR-154): `app/prompt/` is not split by feature, like `app/graph/`; its modules are listed here.
PROMPT_MODULES = {"prompt", "chat", "retrieval", "embedding", "memory", "eval"}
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


def test_the_graph_package_holds_exactly_its_four_entries_and_each_imports() -> None:
    """`app.graph` is not split by feature, so `TOP_LEVEL_MODULES` does not describe it (ADR-148)."""
    graph = importlib.import_module("app.graph")
    names = {entry.name for entry in pkgutil.iter_modules(graph.__path__)}

    assert names == {"state", "nodes", "graph", "memory"}
    assert [
        importlib.import_module(f"app.graph.{name}").__name__ for name in sorted(names)
    ] == [
        "app.graph.graph",
        "app.graph.memory",
        "app.graph.nodes",
        "app.graph.state",
    ]


def test_the_memory_package_holds_its_nodes_and_the_summary() -> None:
    names = [
        info.name
        for info in pkgutil.walk_packages(
            importlib.import_module("app.graph.memory").__path__, "app.graph.memory."
        )
    ]

    assert sorted(names) == [
        "app.graph.memory.nodes",
        "app.graph.memory.summarize",
        "app.graph.memory.summarize.summarizer",
        "app.graph.memory.summarize.utils",
        "app.graph.memory.summarize.utils.summary_tasks",
        "app.graph.memory.summarize.utils.summary_writer",
        "app.graph.memory.summarize.utils.thread_locks",
        "app.graph.memory.summarize.utils.token_budget",
    ]
    assert [importlib.import_module(name).__name__ for name in names] == names


def test_the_prompt_package_holds_its_modules_and_imports_no_feature_code() -> None:
    package = importlib.import_module("app.prompt")
    modules = {entry.name for entry in pkgutil.iter_modules(package.__path__)}

    assert modules == PROMPT_MODULES
    for name in modules:
        source = pathlib.Path(
            importlib.import_module(f"app.prompt.{name}").__file__ or ""
        ).read_text()
        for forbidden in ("app.services", "app.graph", "app.routers"):
            assert forbidden not in source, f"app.prompt.{name} imports {forbidden}"
