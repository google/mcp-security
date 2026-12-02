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
"""End-to-end tests of the investigation with scripted models.

The gateway runs as a real stdio subprocess in --demo mode, so these tests
cover the same path as a live run, minus Chronicle, GTI and OpenAI.
"""

import json
import stat
import uuid

import pytest
from agents import Agent, ModelSettings, RunConfig
from agents.run_config import CallModelData, ModelInputData
from agents.testing import ScriptedModel, assistant_message, function_call
from agents.tracing import add_trace_processor
from mcp.types import Tool as MCPTool

from redacting_gateway import demo
from redacting_gateway.redaction import TokenMap
from secops_investigator import cli, pipeline, report
from secops_investigator.demo_models import demo_models

CANARIES = [
    "avasquez",
    "Vasquez",
    demo.C2_IP,
    demo.CDN_IP,
    demo.HOST_IP,
    demo.FILE_SERVER_IP,
    demo.CONFIG.project_id,
    demo.CONFIG.customer_id,
]


def canaries_in(text: str) -> list[str]:
    lowered = text.lower()
    return [canary for canary in CANARIES if canary.lower() in lowered]


async def run_demo(
    tmp_path, models=None, alert_id=demo.ALERT_ID, use_gti=True, secrets=None
):
    run_id = uuid.uuid4().hex
    run_dir = cli.make_run_dir(tmp_path / "runs", run_id)
    models = models or demo_models()
    journal = pipeline.Journal(run_dir / "journal.jsonl")
    async with cli.gateway_server(
        run_dir, run_id, demo=True, use_gti=use_gti
    ) as server:
        investigation = await pipeline.investigate(
            server,
            alert_id,
            models,
            map_path=run_dir / report.MAP_NAME,
            secrets=demo.CONFIG.tenant_labels if secrets is None else secrets,
            journal=journal,
            use_gti=use_gti,
        )
    map_path = run_dir / report.MAP_NAME
    token_map = (
        TokenMap.load(map_path) if map_path.exists() else TokenMap(run_id=run_id)
    )
    text = report.render(investigation, run_id, "demo", token_map)
    report.write_private(run_dir / report.REPORT_NAME, text)
    return investigation, models, run_dir, text


def sent_to_model(model: ScriptedModel) -> str:
    """Everything a scripted model received: instructions, input and tool definitions."""
    parts = []
    for call in model.calls:
        tools = [
            {"name": tool.name, "schema": getattr(tool, "params_json_schema", None)}
            for tool in call.tools
        ]
        parts.append(
            json.dumps([call.system_instructions, call.input, tools], default=str)
        )
    return "\n".join(parts)


async def test_demo_run_succeeds_and_nothing_real_reaches_the_model(tmp_path) -> None:
    investigation, models, run_dir, text = await run_demo(tmp_path)

    assert investigation.status == "SUCCESS"
    for name, model in models.items():
        model.assert_complete()
        assert canaries_in(sent_to_model(model)) == [], name
        assert all(call.model_settings.store is False for call in model.calls), name
    assert canaries_in(text) == []
    assert canaries_in((run_dir / "journal.jsonl").read_text()) == []


async def test_each_agent_is_offered_only_its_own_tools(tmp_path) -> None:
    _, models, _, _ = await run_demo(tmp_path)

    offered = {
        name: {tool.name for tool in model.calls[0].tools}
        for name, model in models.items()
    }
    # The demo Chronicle server has no translate_udm_query, so it is never offered.
    assert offered[pipeline.EVIDENCE] == pipeline.TOOLS_BY_AGENT[pipeline.EVIDENCE] - {
        "translate_udm_query"
    }
    assert offered[pipeline.LATERAL] == pipeline.TOOLS_BY_AGENT[pipeline.LATERAL] - {
        "translate_udm_query"
    }
    assert (
        offered[pipeline.THREAT_INTEL] == pipeline.TOOLS_BY_AGENT[pipeline.THREAT_INTEL]
    )
    assert offered[pipeline.SUMMARY] == set()


async def test_threat_intel_enriches_external_indicators_from_the_evidence(
    tmp_path,
) -> None:
    investigation, _, _, _ = await run_demo(tmp_path)

    intel = next(s for s in investigation.sections if s.name == pipeline.THREAT_INTEL)
    looked_up = sorted(call.tool for call in intel.calls)
    assert looked_up == [
        "get_file_report",
        "get_ip_address_report",
        "get_ip_address_report",
    ]
    assert all(call.status == "OK" for call in intel.calls)


async def test_report_has_banner_coverage_and_legend_and_files_are_private(
    tmp_path,
) -> None:
    _, _, run_dir, text = await run_demo(tmp_path)

    assert "> **Redacted report.**" in text
    assert "Status: **SUCCESS**" in text
    assert "| Threat intelligence | completed | 3 | none |" in text
    assert "| [[IP_EXT_001]] | External IP address |" in text
    assert stat.S_IMODE(run_dir.stat().st_mode) == 0o700
    for name in (report.REPORT_NAME, report.MAP_NAME, "journal.jsonl", "gateway.log"):
        assert stat.S_IMODE((run_dir / name).stat().st_mode) == 0o600, name


async def test_reveal_restores_real_values_only_with_the_matching_map(tmp_path) -> None:
    _, _, run_dir, _ = await run_demo(tmp_path)
    _, _, other_dir, _ = await run_demo(tmp_path)
    report_path = run_dir / report.REPORT_NAME

    with pytest.raises(report.RevealError, match="belongs to run"):
        report.reveal(report_path, other_dir / report.MAP_NAME)
    revealed_path, unknown = report.reveal(report_path)

    revealed = revealed_path.read_text()
    assert unknown == 0
    assert demo.C2_IP in revealed and "avasquez" in revealed
    assert "Do not share" in revealed
    assert stat.S_IMODE(revealed_path.stat().st_mode) == 0o600
    with pytest.raises(FileExistsError):
        report.reveal(report_path)


async def test_a_lookup_that_did_not_happen_makes_the_run_partial(tmp_path) -> None:
    models = demo_models()
    models[pipeline.THREAT_INTEL] = ScriptedModel(
        [
            [
                function_call(
                    "get_ip_address_report",
                    {"ip_address": "[[IP_EXT_999]]"},
                    call_id="c1",
                )
            ],
            [
                assistant_message(
                    json.dumps({"summary": "x", "observations": [], "indicators": []})
                )
            ],
        ]
    )

    investigation, _, _, text = await run_demo(tmp_path, models=models)

    assert investigation.status == "PARTIAL"
    assert "`get_ip_address_report` UNRESOLVED_PLACEHOLDER" in text


async def test_placeholders_the_model_invents_make_the_run_partial(tmp_path) -> None:
    models = demo_models()
    answer = {
        "severity": "low",
        "summary": "[[IP_EXT_404]] did it.",
        "ioc_attribution": [],
        "containment": [],
    }
    models[pipeline.SUMMARY] = ScriptedModel([[assistant_message(json.dumps(answer))]])

    investigation, _, _, text = await run_demo(tmp_path, models=models)

    assert investigation.status == "PARTIAL"
    assert "match no real value: [[IP_EXT_404]]" in text
    assert "| [[IP_EXT_404]] |" not in text


async def test_a_failed_section_is_reported_as_missing_not_negative(tmp_path) -> None:
    models = demo_models()
    models[pipeline.LATERAL] = ScriptedModel([RuntimeError("model unavailable")])

    investigation, _, _, text = await run_demo(tmp_path, models=models)

    assert investigation.status == "PARTIAL"
    assert "| Lateral movement and user risk | failed (RuntimeError) |" in text
    assert "Its findings are missing, not negative." in text


async def test_an_unknown_alert_fails_without_calling_any_model(tmp_path) -> None:
    investigation, models, _, text = await run_demo(tmp_path, alert_id="de_missing")

    assert investigation.status == "FAILED"
    assert "could not be fetched (status NOT_FOUND)" in text
    assert all(not model.calls for model in models.values())


async def test_without_gti_there_is_no_threat_intel_section(tmp_path) -> None:
    investigation, models, _, _ = await run_demo(tmp_path, use_gti=False)

    assert [s.name for s in investigation.sections] == [
        pipeline.EVIDENCE,
        pipeline.LATERAL,
    ]
    assert not models[pipeline.THREAT_INTEL].calls


def test_egress_guard_blocks_a_request_holding_a_real_value(tmp_path) -> None:
    token_map = TokenMap(run_id="x")
    token_map.token_for("USER", "user:zqcanary", "zqcanary")
    token_map.save(tmp_path / "map.json")
    guard = pipeline.EgressGuard(tmp_path / "map.json", {"zq-project-316": "[project]"})
    agent = Agent(name="a")

    def data(text: str) -> CallModelData:
        return CallModelData(
            model_data=ModelInputData(
                input=[{"role": "user", "content": text}], instructions="i"
            ),
            agent=agent,
            context=None,
        )

    assert (
        guard(data("[[USER_001]] logged in")).input[0]["content"]
        == "[[USER_001]] logged in"
    )
    for leaked in ("zqcanary logged in", "from 203.0.113.9", "projects/zq-project-316"):
        with pytest.raises(pipeline.EgressBlocked):
            guard(data(leaked))
    assert guard.blocked == 3


async def test_a_blocked_request_never_reaches_the_model(tmp_path) -> None:
    token_map = TokenMap(run_id="x")
    token_map.token_for("IP_EXT", "ip:203.0.113.9", "203.0.113.9")
    token_map.save(tmp_path / "map.json")
    guard = pipeline.EgressGuard(tmp_path / "map.json", {})
    model = ScriptedModel(
        [
            [
                assistant_message(
                    json.dumps(
                        {
                            "severity": "x",
                            "summary": "x",
                            "ioc_attribution": [],
                            "containment": [],
                        }
                    )
                )
            ]
        ]
    )
    run_config = RunConfig(
        tracing_disabled=True,
        model_settings=ModelSettings(store=False),
        call_model_input_filter=guard,
    )

    section = await pipeline._run_section(
        pipeline.SUMMARY,
        "summarize 203.0.113.9",
        model=model,
        server=None,
        run_config=run_config,
        journal=pipeline.Journal(tmp_path / "journal.jsonl"),
        max_turns=2,
        output_type=pipeline.Synthesis,
    )

    assert section.error is not None
    assert guard.blocked == 1
    assert model.calls == ()


def test_cli_demo_exits_with_the_run_status_and_emits_no_traces(
    tmp_path, monkeypatch
) -> None:
    class Collector:
        def __init__(self) -> None:
            self.events: list[str] = []

        def on_trace_start(self, trace) -> None:
            self.events.append("trace")

        def on_trace_end(self, trace) -> None:
            pass

        def on_span_start(self, span) -> None:
            self.events.append("span")

        def on_span_end(self, span) -> None:
            pass

        def shutdown(self) -> None:
            pass

        def force_flush(self) -> None:
            pass

    collector = Collector()
    add_trace_processor(collector)
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test-not-a-real-key")

    assert cli.main(["--demo", "--out-dir", str(tmp_path)]) == cli.EXIT_SUCCESS
    assert collector.events == []
    (run_dir,) = tmp_path.iterdir()
    assert cli.main(["--reveal", str(run_dir / report.REPORT_NAME)]) == cli.EXIT_SUCCESS
    assert (
        cli.main(["--reveal", str(run_dir / report.REPORT_NAME)]) == cli.EXIT_PROBLEMS
    )


def test_live_mode_needs_openai_settings(monkeypatch, capsys) -> None:
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_MODEL", raising=False)

    assert cli.main(["--alert-id", "de_1"]) == cli.EXIT_PROBLEMS
    assert "OPENAI_API_KEY_MISSING" in capsys.readouterr().err


def test_external_indicators_skip_internal_values_and_dedupe() -> None:
    texts = [
        "[[IP_EXT_001]] and [[IP_INT_001]] and " + "ab" * 32,
        "[[IP_EXT_001]] again",
    ]
    extra = [
        "evil.example.com",
        "[[USER_001]]",
        "http://[[IP_EXT_002]]/x",
        "host [[IP_INT_002]]",
        "",
    ]

    assert pipeline.external_indicators(texts, extra, limit=10) == [
        "[[IP_EXT_001]]",
        "ab" * 32,
        "evil.example.com",
        "http://[[IP_EXT_002]]/x",
    ]
    assert len(pipeline.external_indicators(texts, extra, limit=2)) == 2


@pytest.mark.parametrize(
    ("schema", "expected"),
    [
        ({"properties": {"alert_id": {}, "x": {}}, "required": ["x"]}, "alert_id"),
        (
            {"properties": {"alertId": {}, "view": {}}, "required": ["alertId"]},
            "alertId",
        ),
        ({}, "alert_id"),
    ],
)
def test_alert_argument_is_read_from_the_schema(schema, expected) -> None:
    assert (
        pipeline.alert_argument(
            MCPTool(name="get_security_alert", inputSchema={"type": "object", **schema})
        )
        == expected
    )


def test_an_ambiguous_alert_schema_is_an_error() -> None:
    tool = MCPTool(
        name="get_security_alert",
        inputSchema={"type": "object", "properties": {"a": {}, "b": {}}},
    )
    with pytest.raises(ValueError, match="Cannot tell"):
        pipeline.alert_argument(tool)


@pytest.mark.parametrize(
    ("text", "status"),
    [
        ('{"status": "OK", "result": {}}', "OK"),
        (
            '{"status": "QUOTA", "error": "x'
            + "y" * 50
            + "\n[truncated: showing 60 of 900 characters]",
            "QUOTA",
        ),
        ("not json", "UNPARSED"),
    ],
)
def test_status_is_read_even_from_truncated_results(text, status) -> None:
    assert pipeline.status_of(text) == status


async def test_the_egress_guard_checks_every_model_request(tmp_path) -> None:
    """A value the gateway does not redact, but the guard knows, blocks each request that holds it."""
    secrets = {**demo.CONFIG.tenant_labels, "SRV-APP-04": "[host]"}

    investigation, models, _, text = await run_demo(tmp_path, secrets=secrets)

    # The alert (with the host name) goes to evidence, lateral movement and the
    # summary; the threat-intel prompt lists indicators only, so it is sent.
    assert investigation.egress_blocks == 3
    assert investigation.status == "PARTIAL"
    for name in (pipeline.EVIDENCE, pipeline.LATERAL, pipeline.SUMMARY):
        assert not models[name].calls, name
    assert models[pipeline.THREAT_INTEL].calls
    assert "3 request(s) to OpenAI were blocked" in text
