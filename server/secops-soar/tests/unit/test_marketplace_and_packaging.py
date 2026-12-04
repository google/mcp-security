# Copyright 2026 Google LLC
#
# Licensed under the Apache License, Version 2.0 (the "License");
# you may not use this file except in compliance with the License.
# You may obtain a copy of the License at
#
#      https://www.apache.org/licenses/LICENSE-2.0
#
# Unless required by applicable law or agreed to in writing, software
# distributed under the License is distributed on an "AS IS" BASIS,
# WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
# See the License for the specific language governing permissions and
# limitations under the License.

"""Unit tests for setup.py packaging dependency synchronization (Fixes #294)."""

import ast
import pathlib
import tomllib


def _parse_setup_install_requires(setup_file: pathlib.Path) -> list[str]:
    """Extract literal string entries from install_requires in setup.py."""
    tree = ast.parse(setup_file.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for kw in node.keywords:
                if kw.arg == "install_requires":
                    return ast.literal_eval(kw.value)
    raise AssertionError("install_requires not found in setup.py")


def test_setup_py_declares_python_dotenv() -> None:
    """Verify setup.py install_requires includes python-dotenv matching pyproject.toml."""
    package_dir = pathlib.Path(__file__).resolve().parents[2]
    setup_file = package_dir / "setup.py"
    pyproject_file = package_dir / "pyproject.toml"
    assert setup_file.exists(), f"setup.py not found at {setup_file}"
    assert pyproject_file.exists(), f"pyproject.toml not found at {pyproject_file}"

    setup_requires = _parse_setup_install_requires(setup_file)
    pyproject_deps = tomllib.loads(pyproject_file.read_text(encoding="utf-8"))[
        "project"
    ]["dependencies"]

    assert "python-dotenv>=1.0.0" in setup_requires, (
        "python-dotenv>=1.0.0 missing from setup.py"
    )
    assert "python-dotenv>=1.0.0" in pyproject_deps, (
        "python-dotenv>=1.0.0 missing from pyproject.toml"
    )
    assert set(setup_requires) == set(pyproject_deps)
