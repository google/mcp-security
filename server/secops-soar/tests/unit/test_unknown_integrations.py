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
"""--integrations names that match no marketplace module must be reported."""

import logging

from secops_soar_mcp import server


def test_unknown_names_are_warned_with_suggestions(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger=server.logger.name):
        enabled = server.get_enabled_integrations_set("CSV, Email, Tenable IO")

    assert enabled == {"csv", "email", "tenableio"}
    messages = [record.getMessage() for record in caplog.records]
    assert len(messages) == 2
    assert messages[0].startswith("Integration 'email' matches no module")
    assert "Did you mean: emailv2" in messages[0]
    assert messages[1].startswith("Integration 'tenableio' matches no module")
    assert "tenable.io" in messages[1]


def test_known_names_produce_no_warning(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger=server.logger.name):
        server.get_enabled_integrations_set("CSV,Email V2,tenable.io")

    assert caplog.records == []


def test_a_name_with_no_close_match_gets_no_suggestion(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger=server.logger.name):
        server.get_enabled_integrations_set("zzqqxx")

    (record,) = caplog.records
    assert "Did you mean" not in record.getMessage()


def test_suggestions_are_passed_as_lazy_logging_arguments(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger=server.logger.name):
        server.get_enabled_integrations_set("Email,zzqqxx")

    with_hint, without_hint = caplog.records
    # The hint is a logging argument, not text interpolated before the call.
    assert with_hint.args[:2] == ("email", server.MARKETPLACE_DIR)
    assert with_hint.args[2].startswith("emailv2")
    assert "Did you mean: %s?" in with_hint.msg
    assert without_hint.args == ("zzqqxx", server.MARKETPLACE_DIR)
    assert "Did you mean" not in without_hint.msg


def test_missing_marketplace_dir_logs_no_unknown_warning(
    caplog, monkeypatch, tmp_path
) -> None:
    monkeypatch.setattr(server, "MARKETPLACE_DIR", tmp_path / "missing")

    with caplog.at_level(logging.WARNING, logger=server.logger.name):
        server.warn_unknown_integrations({"csv"})

    assert caplog.records == []


def test_a_directory_named_like_a_module_is_not_a_module(
    caplog, monkeypatch, tmp_path
) -> None:
    (tmp_path / "real.py").write_text("")
    (tmp_path / "foo.py").mkdir()
    monkeypatch.setattr(server, "MARKETPLACE_DIR", tmp_path)

    with caplog.at_level(logging.WARNING, logger=server.logger.name):
        server.warn_unknown_integrations({"real", "foo"})

    (record,) = caplog.records
    assert record.args[0] == "foo"


def test_separator_only_entries_never_become_empty_names(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger=server.logger.name):
        enabled = server.get_enabled_integrations_set("CSV, / , ")

    assert enabled == {"csv"}
    assert caplog.records == []


def test_input_with_only_separators_enables_nothing(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger=server.logger.name):
        enabled = server.get_enabled_integrations_set("///")

    assert enabled == set()
    (record,) = caplog.records
    assert "list was empty after parsing" in record.getMessage()


def test_tab_separated_entries_are_stripped(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger=server.logger.name):
        enabled = server.get_enabled_integrations_set("CSV,\tEmail V2\t")

    assert enabled == {"csv", "emailv2"}
    assert caplog.records == []
