"""`set-ports.sh`, which derives host ports for a second compose stack. Task: POC-11.2, RAG-1.1.

The script runs as its own process, from a copy placed in a temp directory, so the repo's own env files are never touched.
"""

import os
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[3] / "set-ports.sh"


@pytest.fixture
def project(tmp_path: Path) -> Path:
    shutil.copy(SCRIPT, tmp_path / "set-ports.sh")
    (tmp_path / "api").mkdir()
    (tmp_path / "client").mkdir()
    return tmp_path


def run(
    project: Path, *args: str, cwd: Path | None = None
) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        ["/bin/sh", "-c", '"$SCRIPT" $ARGUMENTS'],
        env={
            "SCRIPT": str(project / "set-ports.sh"),
            "ARGUMENTS": " ".join(args),
            "PATH": os.environ["PATH"],
        },
        cwd=cwd or project,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )


def env_values(project: Path, name: str = ".env") -> dict[str, str]:
    lines = (project / name).read_text().splitlines()
    return dict(line.split("=", 1) for line in lines if "=" in line)


def test_base_port_gives_each_published_service_a_consecutive_port(
    project: Path,
) -> None:
    result = run(project, "4000")

    assert result.returncode == 0, result.stderr
    assert env_values(project) == {
        "EXPOSE_CLIENT_PORT": "4000",
        "EXPOSE_API_PORT": "4001",
        "EXPOSE_POSTGRES_PORT": "4002",
        "EXPOSE_REDIS_PORT": "4003",
        "EXPOSE_KAFKA_PORT": "4004",
        "EXPOSE_LANGFUSE_PORT": "4005",
        "EXPOSE_NEO4J_PORT": "4006",
    }


def test_the_local_api_run_gets_its_ports_and_the_client_origin(
    project: Path,
) -> None:
    run(project, "4000")

    assert env_values(project, "api/.env") == {
        "PORT": "4001",
        "REDIS_PORT": "4003",
        "CORS_ORIGINS": "http://localhost:4000",
        "KAFKA_BOOTSTRAP_SERVERS": "localhost:4004",
        "NEO4J_URI": "bolt://localhost:4006",
    }


def test_the_local_client_run_gets_the_api_address_on_the_new_api_port(
    project: Path,
) -> None:
    run(project, "4000")

    assert env_values(project, "client/.env") == {"API_URL": "http://localhost:4001"}


def test_an_existing_client_file_changes_only_its_api_url(project: Path) -> None:
    (project / "client" / ".env").write_text(
        "OTHER=keep\nAPI_URL=http://localhost:3001\n"
    )

    run(project, "4000")

    assert env_values(project, "client/.env") == {
        "OTHER": "keep",
        "API_URL": "http://localhost:4001",
    }


def test_the_container_client_file_is_never_written(project: Path) -> None:
    (project / "client" / ".env.development").write_text("API_URL=http://api:3001\n")

    run(project, "4000")

    assert env_values(project, "client/.env.development") == {
        "API_URL": "http://api:3001"
    }


def test_no_client_directory_means_no_client_file_and_a_clean_exit(
    project: Path,
) -> None:
    (project / "client").rmdir()

    result = run(project, "4000")

    assert result.returncode == 0, result.stderr
    assert not (project / "client").exists()


def test_an_existing_development_file_changes_only_its_cors_origins(
    project: Path,
) -> None:
    (project / "api" / ".env.development").write_text(
        "PORT=3001\nCORS_ORIGINS=http://localhost:5173\n"
    )

    run(project, "4000")

    assert env_values(project, "api/.env.development") == {
        "PORT": "3001",
        "CORS_ORIGINS": "http://localhost:4000",
    }


def test_a_missing_development_file_is_not_created(project: Path) -> None:
    run(project, "4000")

    assert not (project / "api" / ".env.development").exists()


def test_a_second_run_leaves_the_files_unchanged(project: Path) -> None:
    run(project, "4000")
    first = [(project / name).read_bytes() for name in (".env", "api/.env")]

    result = run(project, "4000")

    assert result.returncode == 0
    assert [(project / name).read_bytes() for name in (".env", "api/.env")] == first


def test_an_existing_database_url_changes_only_its_port(project: Path) -> None:
    (project / "api" / ".env").write_text(
        "DATABASE_URL=postgresql+asyncpg://user:pw@localhost:5432/poc\nLOG_LEVEL=INFO\n"
    )

    run(project, "4000")

    values = env_values(project, "api/.env")
    assert values["DATABASE_URL"] == "postgresql+asyncpg://user:pw@localhost:4002/poc"
    assert values["LOG_LEVEL"] == "INFO"


def test_no_database_url_line_means_none_is_added(project: Path) -> None:
    run(project, "4000")

    assert "DATABASE_URL" not in env_values(project, "api/.env")


def test_a_file_without_a_trailing_newline_keeps_its_last_line_intact(
    project: Path,
) -> None:
    (project / ".env").write_text("LOG_LEVEL=INFO")

    run(project, "4000")

    assert env_values(project)["LOG_LEVEL"] == "INFO"


@pytest.mark.parametrize("argument", ["abc", "1023", "65530", "-5", "40.5"])
def test_a_bad_base_port_prints_usage_and_writes_nothing(
    project: Path, argument: str
) -> None:
    result = run(project, argument)

    assert result.returncode == 1
    assert "Usage: ./set-ports.sh" in result.stderr
    assert not (project / ".env").exists()


def test_the_highest_base_port_still_gives_valid_ports(project: Path) -> None:
    result = run(project, "65529")

    assert result.returncode == 0, result.stderr
    assert env_values(project)["EXPOSE_NEO4J_PORT"] == "65535"


def test_no_argument_prints_usage(project: Path) -> None:
    result = run(project)

    assert result.returncode == 1
    assert "Usage: ./set-ports.sh" in result.stderr


def test_running_from_another_directory_writes_next_to_the_script(
    project: Path, tmp_path_factory: pytest.TempPathFactory
) -> None:
    elsewhere = tmp_path_factory.mktemp("elsewhere")

    result = run(project, "4000", cwd=elsewhere)

    assert result.returncode == 0
    assert (project / ".env").exists()
    assert not (elsewhere / ".env").exists()


def test_a_database_url_without_a_port_is_left_alone_with_a_warning(
    project: Path,
) -> None:
    # Arrange
    (project / "api" / ".env").write_text(
        "DATABASE_URL=postgresql+asyncpg://user:pw@localhost/poc\n"
    )

    # Act
    result = run(project, "4000")

    # Assert
    assert (
        result.returncode,
        env_values(project, "api/.env")["DATABASE_URL"],
        "no :port/ to rewrite" in result.stderr,
    ) == (0, "postgresql+asyncpg://user:pw@localhost/poc", True)


def test_rewriting_a_file_keeps_its_permissions_and_leaves_no_temp_file(
    project: Path,
) -> None:
    # The development env file holds the JWT secrets, so a rewrite must not widen who can read it.
    target = project / "api" / ".env.development"
    target.write_text("CORS_ORIGINS=http://localhost:5173\n")
    target.chmod(0o600)

    run(project, "4000")

    assert target.stat().st_mode & 0o777 == 0o600
    assert list(project.rglob("*.tmp")) == []
