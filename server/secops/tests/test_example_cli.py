# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#     http://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.
"""Unit tests for the CLI argument validation in example.py."""

import asyncio
import importlib.util
import pathlib
from unittest.mock import AsyncMock

import pytest

EXAMPLE_PATH = pathlib.Path(__file__).resolve().parent.parent / "example.py"

PROJECT_ENV = "CHRONICLE_PROJECT_ID"
CUSTOMER_ENV = "CHRONICLE_CUSTOMER_ID"
REGION_ENV = "CHRONICLE_REGION"
VALID_PROJECT = "example-project"
VALID_CUSTOMER = "00000000-0000-4000-8000-000000000000"
USAGE_HINT = "Set --project-id and --customer-id"


@pytest.fixture
def example(monkeypatch):
    """Load example.py as a module with the environment and argv cleared."""
    monkeypatch.delenv(PROJECT_ENV, raising=False)
    monkeypatch.delenv(CUSTOMER_ENV, raising=False)
    monkeypatch.delenv(REGION_ENV, raising=False)
    monkeypatch.setattr("sys.argv", ["example.py"])
    spec = importlib.util.spec_from_file_location("secops_example", EXAMPLE_PATH)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    # Never reach the real Chronicle client from these tests.
    monkeypatch.setattr(module, "security_examples", AsyncMock())
    return module


def _run_expecting_usage_error(example, capsys):
    with pytest.raises(SystemExit) as exc_info:
        asyncio.run(example.main())
    assert exc_info.value.code == 2
    assert USAGE_HINT in capsys.readouterr().err
    example.security_examples.assert_not_awaited()


@pytest.mark.parametrize("bad_value", [None, "", "   ", "\t\n"])
def test_bad_project_id_flag_exits_with_usage_error(
    example, monkeypatch, capsys, bad_value
):
    argv = ["example.py", "--customer-id", VALID_CUSTOMER]
    if bad_value is not None:
        argv += ["--project-id", bad_value]
    monkeypatch.setattr("sys.argv", argv)
    _run_expecting_usage_error(example, capsys)


@pytest.mark.parametrize("bad_value", [None, "", "   ", "\t\n"])
def test_bad_customer_id_flag_exits_with_usage_error(
    example, monkeypatch, capsys, bad_value
):
    argv = ["example.py", "--project-id", VALID_PROJECT]
    if bad_value is not None:
        argv += ["--customer-id", bad_value]
    monkeypatch.setattr("sys.argv", argv)
    _run_expecting_usage_error(example, capsys)


@pytest.mark.parametrize("bad_value", [None, "", "   "])
def test_bad_project_id_env_exits_with_usage_error(
    example, monkeypatch, capsys, bad_value
):
    monkeypatch.setenv(CUSTOMER_ENV, VALID_CUSTOMER)
    if bad_value is not None:
        monkeypatch.setenv(PROJECT_ENV, bad_value)
    _run_expecting_usage_error(example, capsys)


@pytest.mark.parametrize("bad_value", [None, "", "   "])
def test_bad_customer_id_env_exits_with_usage_error(
    example, monkeypatch, capsys, bad_value
):
    monkeypatch.setenv(PROJECT_ENV, VALID_PROJECT)
    if bad_value is not None:
        monkeypatch.setenv(CUSTOMER_ENV, bad_value)
    _run_expecting_usage_error(example, capsys)


def test_both_ids_missing_exits_with_usage_error(example, capsys):
    _run_expecting_usage_error(example, capsys)


def test_valid_flags_pass_validation(example, monkeypatch):
    run_examples = example.security_examples
    monkeypatch.setattr(
        "sys.argv",
        [
            "example.py",
            "--project-id",
            f"  {VALID_PROJECT}  ",
            "--customer-id",
            VALID_CUSTOMER,
            "--region",
            "eu",
        ],
    )
    asyncio.run(example.main())
    run_examples.assert_awaited_once_with(VALID_PROJECT, VALID_CUSTOMER, "eu")


def test_valid_env_vars_pass_validation(example, monkeypatch):
    run_examples = example.security_examples
    monkeypatch.setenv(PROJECT_ENV, VALID_PROJECT)
    monkeypatch.setenv(CUSTOMER_ENV, VALID_CUSTOMER)
    asyncio.run(example.main())
    run_examples.assert_awaited_once_with(VALID_PROJECT, VALID_CUSTOMER, "us")
