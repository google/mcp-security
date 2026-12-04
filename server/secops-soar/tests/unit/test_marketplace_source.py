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
"""Marketplace modules must compile without SyntaxWarning.

An invalid escape such as "\\w" in a docstring is a SyntaxWarning today and
will become a SyntaxError in a future Python. Before Python 3.12 it is only a
DeprecationWarning, so both are promoted to errors. A valid but unintended
escape such as "\\f" silently puts a control character into a tool description
or a parameter description.
"""

import ast
import warnings
from pathlib import Path

import pytest

MARKETPLACE_DIR = (
    Path(__file__).resolve().parents[2] / "secops_soar_mcp" / "marketplace"
)


@pytest.mark.parametrize(
    "path", sorted(MARKETPLACE_DIR.glob("*.py")), ids=lambda path: path.name
)
def test_module_compiles_without_syntax_warnings(path: Path) -> None:
    with warnings.catch_warnings():
        warnings.simplefilter("error", SyntaxWarning)
        warnings.filterwarnings(
            "error", r"invalid (octal )?escape sequence", DeprecationWarning
        )
        compile(path.read_text(encoding="utf-8"), str(path), "exec")


def _has_control_character(text: str) -> bool:
    # A CRLF pair is an ordinary line break (some generated descriptions use
    # it); a lone carriage return is still rejected.
    text = text.replace("\r\n", "\n")
    return any((ord(c) < 32 and c not in "\n\t") or ord(c) == 127 for c in text)


def _description_literals(tree: ast.AST):
    """Yield string literals passed as description=... to any call.

    This covers Field(description=...) and PydanticListField(Model,
    description=...), whichever way the callee is spelled.
    """
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            for keyword in node.keywords:
                if (
                    keyword.arg == "description"
                    and isinstance(keyword.value, ast.Constant)
                    and isinstance(keyword.value.value, str)
                ):
                    yield keyword.value.value


@pytest.mark.parametrize(
    "path", sorted(MARKETPLACE_DIR.glob("*.py")), ids=lambda path: path.name
)
def test_tool_descriptions_have_no_control_characters(path: Path) -> None:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef):
            doc = ast.get_docstring(node, clean=False) or ""
            assert not _has_control_character(doc), node.name
    for text in _description_literals(tree):
        assert not _has_control_character(text), text[:80]
