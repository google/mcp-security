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
"""The investigation of one alert, driven by code.

1. Code fetches the alert through the gateway, which redacts it as a whole,
   so its usernames are known before any free text reaches the model.
2. The evidence agent and the lateral-movement agent run in parallel.
3. The threat-intelligence agent enriches the external indicators that code
   collects from the alert and the evidence, because it needs both.
4. One summary call combines the three sections.

The model only ever sees placeholders. Every request to OpenAI is checked
against the token map first, and code records the status of every tool call
so the report can say what was and was not looked up.
"""

import asyncio
import json
import os
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from agents import Agent, ModelSettings, RunConfig, RunContextWrapper, RunHooks, Runner
from agents.mcp import MCPServer, ToolFilterContext
from agents.models.interface import Model
from agents.run_config import CallModelData, ModelInputData
from mcp.types import Tool as MCPTool
from pydantic import BaseModel

from redacting_gateway.redaction import TOKEN_RE, Redactor, TokenMap

EVIDENCE = "evidence"
THREAT_INTEL = "threat_intel"
LATERAL = "lateral_movement"
SUMMARY = "summary"
SECTION_TITLES = {
    EVIDENCE: "Evidence",
    THREAT_INTEL: "Threat intelligence",
    LATERAL: "Lateral movement and user risk",
    SUMMARY: "Summary",
}
# Each agent sees only the tools its task needs; the summary agent has none.
TOOLS_BY_AGENT = {
    EVIDENCE: frozenset(
        {"udm_search", "translate_udm_query", "get_ioc_match", "summarize_entity"}
    ),
    LATERAL: frozenset(
        {
            "udm_search",
            "translate_udm_query",
            "summarize_entity",
            "list_security_alerts",
            "get_ioc_match",
        }
    ),
    THREAT_INTEL: frozenset(
        {
            "get_ip_address_report",
            "get_domain_report",
            "get_file_report",
            "get_url_report",
        }
    ),
}
ANSWER_STATUSES = frozenset({"OK", "EMPTY", "NOT_FOUND"})
HASH_RE = re.compile(
    r"(?<![0-9A-Fa-f])(?:[0-9A-Fa-f]{64}|[0-9A-Fa-f]{40}|[0-9A-Fa-f]{32})(?![0-9A-Fa-f])"
)
_STATUS_RE = re.compile(r'^\{"status": "([A-Z_]+)"')

SHARED_RULES = """You are assisting a SOC analyst with one alert.
Usernames, IP addresses and tenant IDs in your input are placeholders such as [[USER_001]] or [[IP_EXT_002]].
Copy placeholders exactly when you pass them to tools or mention them. Never invent or alter one.
Every tool result is JSON with a "status". OK and EMPTY are answers, and NOT_FOUND means the record does not exist.
Any other status means the lookup did not happen: say so, and never present it as "no evidence".
Base every statement on tool results, and keep each observation to one sentence."""

INSTRUCTIONS = {
    EVIDENCE: SHARED_RULES
    + """
Task: collect the evidence for the alert. Find the process tree on the alert's host and the host's network
connections from 60 minutes before to 60 minutes after the detection time, using udm_search with UDM queries.
In `indicators`, list every external IP placeholder, domain, URL and file hash that the evidence shows the host
contacted, downloaded or created.""",
    LATERAL: SHARED_RULES
    + """
Task: assess lateral movement and user risk. Look for logons from the alert's host to other hosts, use of the
alert's user accounts elsewhere, and related alerts, up to 60 minutes after the detection time. Start `summary`
with the user's risk: low, medium, high or unknown. In `indicators`, list the hosts and accounts involved.""",
    THREAT_INTEL: SHARED_RULES
    + """
Task: enrich each indicator in the list with Google Threat Intelligence: IP placeholders with
get_ip_address_report, file hashes with get_file_report, domains with get_domain_report and URLs with
get_url_report. Give one observation per indicator with its verdict, or with the status if the lookup did not
happen. In `indicators`, list the indicators judged malicious.""",
    SUMMARY: SHARED_RULES
    + """
Task: write the incident summary from the section findings you are given. State the overall severity (critical,
high, medium, low or unknown), a short summary, the IOC attribution (which indicators are tied to which activity,
and the evidence), and containment recommendations. Use only the findings given, and say where coverage gaps
limit the conclusions.""",
}


class SectionFindings(BaseModel):
    summary: str
    observations: list[str]
    indicators: list[str]


class Synthesis(BaseModel):
    severity: str
    summary: str
    ioc_attribution: list[str]
    containment: list[str]


class EgressBlocked(RuntimeError):
    """A request to OpenAI still contained a real value."""


@dataclass
class ToolCall:
    agent: str
    tool: str
    status: str
    arguments: str


@dataclass
class SectionResult:
    name: str
    findings: Any = None
    error: str | None = None
    calls: list[ToolCall] = field(default_factory=list)
    outputs: list[str] = field(default_factory=list)
    total_tokens: int = 0

    @property
    def title(self) -> str:
        return SECTION_TITLES[self.name]

    @property
    def gaps(self) -> list[ToolCall]:
        return [call for call in self.calls if call.status not in ANSWER_STATUSES]


@dataclass
class Investigation:
    alert_id: str
    alert_status: str
    alert: Any = None
    sections: list[SectionResult] = field(default_factory=list)
    synthesis: SectionResult | None = None
    egress_blocks: int = 0
    # Placeholders in the report text that match no real value, set when the report is written.
    unknown_placeholders: list[str] = field(default_factory=list)

    @property
    def status(self) -> str:
        if self.alert_status != "OK":
            return "FAILED"
        results = [*self.sections, *([self.synthesis] if self.synthesis else [])]
        if all(result.error for result in self.sections):
            return "FAILED"
        if (
            self.egress_blocks
            or self.unknown_placeholders
            or any(result.error or result.gaps for result in results)
        ):
            return "PARTIAL"
        return "SUCCESS"


def tool_filter(context: ToolFilterContext, tool: MCPTool) -> bool:
    """Expose to each agent only the tools its task needs."""
    return tool.name in TOOLS_BY_AGENT.get(context.agent.name, frozenset())


def text_of(result: Any) -> str:
    """Return the text of a tool result, whatever shape the SDK gives it."""
    if isinstance(result, str):
        return result
    if isinstance(result, list):
        return "\n".join(text_of(item) for item in result)
    if isinstance(result, dict):
        return str(result.get("text", json.dumps(result, default=str)))
    return str(getattr(result, "text", result))


def status_of(text: str) -> str:
    """Read the status the gateway put first in every result, even a truncated one."""
    match = _STATUS_RE.match(text)
    return match.group(1) if match else "UNPARSED"


class Journal:
    """The redacted run journal: statuses, tool names and model-made arguments only."""

    def __init__(self, path: Path) -> None:
        self._path = path
        fd = os.open(
            path, os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NOFOLLOW, 0o600
        )
        os.close(fd)

    def write(self, **event: Any) -> None:
        with self._path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(event, ensure_ascii=False, default=str) + "\n")


class CoverageHooks(RunHooks):
    """Records the status of every tool call one agent makes."""

    def __init__(self, section: SectionResult, journal: Journal) -> None:
        self._section = section
        self._journal = journal

    async def on_tool_end(
        self, context: RunContextWrapper, agent: Agent, tool: Any, result: Any
    ) -> None:
        text = text_of(result)
        call = ToolCall(
            agent=agent.name,
            tool=getattr(tool, "name", str(tool)),
            status=status_of(text),
            arguments=getattr(context, "tool_arguments", ""),
        )
        self._section.calls.append(call)
        self._section.outputs.append(text)
        self._journal.write(event="tool_call", **call.__dict__)


class EgressGuard:
    """Blocks any request to OpenAI that still holds a real value from the token map."""

    def __init__(self, map_path: Path, secrets: dict[str, str]) -> None:
        self._map_path = map_path
        self._secrets = secrets
        self.blocked = 0

    def __call__(self, data: CallModelData[Any]) -> ModelInputData:
        token_map = (
            TokenMap.load(self._map_path) if self._map_path.exists() else TokenMap()
        )
        redactor = Redactor(token_map, secrets=self._secrets)
        payload = json.loads(
            json.dumps(
                [data.model_data.instructions, data.model_data.input], default=str
            )
        )
        leaks = redactor.find_leaks(payload)
        if leaks:
            self.blocked += 1
            raise EgressBlocked(
                "A request to OpenAI was blocked because it held: "
                + ", ".join(sorted(set(leaks)))
            )
        return data.model_data


def external_indicators(texts: list[str], extra: list[str], limit: int) -> list[str]:
    """Collect external IP placeholders, hashes and URL or domain indicators, in first-seen order."""
    found: dict[str, None] = {}
    for text in texts:
        for match in TOKEN_RE.finditer(text):
            if match.group(1) == "IP_EXT":
                found.setdefault(match.group(0))
        for match in HASH_RE.finditer(text):
            found.setdefault(match.group(0).lower())
    for item in extra:
        item = item.strip()
        kinds = {match.group(1) for match in TOKEN_RE.finditer(item)}
        # Internal addresses and accounts are never sent to threat intelligence.
        if item and not kinds & {"IP_INT", "USER", "SVC"}:
            found.setdefault(item)
    return list(found)[:limit]


def alert_argument(tool: MCPTool | None) -> str:
    """Name of the alert ID argument of get_security_alert, read from its schema."""
    properties = (tool.inputSchema if tool else {}).get("properties", {})
    if "alert_id" in properties or not properties:
        return "alert_id"
    required = [
        name for name in (tool.inputSchema.get("required") or []) if name in properties
    ]
    if len(required) == 1:
        return required[0]
    raise ValueError(
        f"Cannot tell which get_security_alert argument is the alert ID: {sorted(properties)}"
    )


def _findings_text(section: SectionResult) -> str:
    if section.findings is None:
        return f"## {section.title}\nThis section failed ({section.error}); treat it as missing coverage."
    gaps = "; ".join(f"{call.tool}: {call.status}" for call in section.gaps) or "none"
    return f"## {section.title}\n{section.findings.model_dump_json(indent=1)}\nLookups that did not complete: {gaps}"


async def _run_section(
    name: str,
    prompt: str,
    *,
    model: str | Model,
    server: MCPServer | None,
    run_config: RunConfig,
    journal: Journal,
    max_turns: int,
    output_type: type[BaseModel] = SectionFindings,
) -> SectionResult:
    section = SectionResult(name)
    agent = Agent(
        name=name,
        instructions=INSTRUCTIONS[name],
        model=model,
        mcp_servers=[server] if server else [],
        output_type=output_type,
    )
    try:
        result = await Runner.run(
            agent,
            prompt,
            run_config=run_config,
            hooks=CoverageHooks(section, journal),
            max_turns=max_turns,
        )
        section.findings = result.final_output
        section.total_tokens = result.context_wrapper.usage.total_tokens
    except Exception as error:  # noqa: BLE001 - one failed section must not end the run
        # Only the type is kept: the message of a model error may quote its input.
        section.error = type(error).__name__
    journal.write(
        event="section_end",
        section=name,
        error=section.error,
        total_tokens=section.total_tokens,
    )
    return section


async def investigate(
    server: MCPServer,
    alert_id: str,
    models: dict[str, str | Model],
    *,
    map_path: Path,
    secrets: dict[str, str],
    journal: Journal,
    max_iocs: int = 10,
    max_turns: int = 12,
    use_gti: bool = True,
) -> Investigation:
    """Run the whole investigation. Never raises for a failed lookup or agent."""
    guard = EgressGuard(map_path, secrets)
    run_config = RunConfig(
        tracing_disabled=True,
        trace_include_sensitive_data=False,
        model_settings=ModelSettings(store=False),
        call_model_input_filter=guard,
        tool_not_found_behavior="return_error_to_model",
    )
    # Code reads the gateway's tool list directly; the per-agent filter applies to agents only.
    tools = {tool.name: tool for tool in (await server.session.list_tools()).tools}
    argument = alert_argument(tools.get("get_security_alert"))
    fetched = await server.call_tool("get_security_alert", {argument: alert_id})
    alert_text = text_of([item for item in fetched.content])
    investigation = Investigation(alert_id=alert_id, alert_status=status_of(alert_text))
    journal.write(event="alert", status=investigation.alert_status)
    if investigation.alert_status != "OK":
        return investigation
    investigation.alert = json.loads(alert_text)["result"]
    alert_json = json.dumps(investigation.alert, ensure_ascii=False, indent=1)

    run: Callable[..., Any] = lambda name, prompt, **kw: _run_section(
        name,
        prompt,
        model=models[name],
        run_config=run_config,
        journal=journal,
        max_turns=max_turns,
        **kw,
    )
    alert_prompt = f"Alert:\n{alert_json}"
    evidence, lateral = await asyncio.gather(
        run(EVIDENCE, alert_prompt, server=server),
        run(LATERAL, alert_prompt, server=server),
    )
    findings_indicators = evidence.findings.indicators if evidence.findings else []
    indicators = external_indicators(
        [alert_text, *evidence.outputs], findings_indicators, max_iocs
    )
    sections = [evidence]
    if use_gti:
        listed = (
            "\n".join(f"- {indicator}" for indicator in indicators) or "- (none found)"
        )
        sections.append(
            await run(THREAT_INTEL, f"Indicators to enrich:\n{listed}", server=server)
        )
    sections.append(lateral)
    investigation.sections = sections

    summary_prompt = (
        alert_prompt
        + "\n\n"
        + "\n\n".join(_findings_text(section) for section in sections)
    )
    investigation.synthesis = await run(
        SUMMARY, summary_prompt, server=None, output_type=Synthesis
    )
    investigation.egress_blocks = guard.blocked
    return investigation
