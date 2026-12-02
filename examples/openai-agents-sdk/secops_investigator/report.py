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
"""The redacted incident report, written by code, and the local reveal step."""

import os
import re
from datetime import UTC, datetime
from pathlib import Path

from redacting_gateway.redaction import TOKEN_RE, TokenMap

from .pipeline import Investigation, SectionResult

REPORT_NAME = "incident_summary.md"
MAP_NAME = "token_map.json"
REVEALED_NAME = "incident_summary.revealed.md"
_RUN_ID_RE = re.compile(r"^- Run ID: `([0-9a-f]{32})`$", re.MULTILINE)
KIND_LABELS = {
    "IP_INT": "Internal IP address",
    "IP_EXT": "External IP address",
    "USER": "User account",
    "SVC": "Service account",
}


class RevealError(RuntimeError):
    """The report and the map do not belong together."""


def write_private(path: Path, text: str) -> None:
    """Create a new file readable by the owner only; never overwrite one."""
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(text)


def _bullets(items: list[str]) -> list[str]:
    return [f"- {item}" for item in items] or ["- None reported."]


def _section_lines(section: SectionResult) -> list[str]:
    lines = [f"## {section.title}", ""]
    if section.findings is None:
        return [
            *lines,
            f"This section did not complete ({section.error}). Its findings are missing, not negative.",
            "",
        ]
    findings = section.findings
    lines += [
        findings.summary,
        "",
        "Observations:",
        "",
        *_bullets(findings.observations),
        "",
    ]
    lines += ["Indicators:", "", *_bullets(findings.indicators), ""]
    return lines


def _coverage_lines(investigation: Investigation) -> list[str]:
    lines = [
        "## Coverage",
        "",
        f"Status: **{investigation.status}**. A lookup that did not complete is not evidence of absence.",
        "",
    ]
    if investigation.alert_status != "OK":
        return [
            *lines,
            f"The alert could not be fetched (status {investigation.alert_status}).",
            "",
        ]
    lines += [
        "| Section | Result | Tool calls | Lookups that did not complete |",
        "| --- | --- | --- | --- |",
    ]
    for section in [*investigation.sections, investigation.synthesis]:
        if section is None:
            continue
        result = f"failed ({section.error})" if section.error else "completed"
        gaps = (
            ", ".join(f"`{call.tool}` {call.status}" for call in section.gaps) or "none"
        )
        lines.append(f"| {section.title} | {result} | {len(section.calls)} | {gaps} |")
    lines.append("")
    if investigation.egress_blocks:
        lines += [
            (
                f"**{investigation.egress_blocks} request(s) to OpenAI were blocked** because they still held a real "
                "value. Check the gateway log on this machine."
            ),
            "",
        ]
    return lines


def render(
    investigation: Investigation, run_id: str, model_name: str, token_map: TokenMap
) -> str:
    """Render the report, then add the coverage block and the placeholder legend."""
    synthesis = investigation.synthesis
    body: list[str] = []
    if synthesis is not None and synthesis.findings is not None:
        findings = synthesis.findings
        body += [
            "## Summary",
            "",
            f"Severity: **{findings.severity}**",
            "",
            findings.summary,
            "",
            "## IOC attribution",
            "",
            *_bullets(findings.ioc_attribution),
            "",
            "## Containment recommendations",
            "",
            *_bullets(findings.containment),
            "",
        ]
    elif synthesis is not None:
        body += [
            "## Summary",
            "",
            f"The summary step did not complete ({synthesis.error}).",
            "",
        ]
    for section in investigation.sections:
        body += _section_lines(section)

    text = "\n".join(body)
    unknown = sorted(
        {
            m.group(0)
            for m in TOKEN_RE.finditer(text)
            if token_map.value_for(m.group(0)) is None
        }
    )
    investigation.unknown_placeholders = unknown
    coverage = _coverage_lines(investigation)
    if unknown:
        coverage += [
            f"Placeholders the model wrote that match no real value: {', '.join(unknown)}.",
            "",
        ]

    used = sorted(
        {
            m.group(0): m.group(1)
            for m in TOKEN_RE.finditer(text)
            if m.group(0) not in unknown
        }.items(),
        key=lambda item: (item[1], item[0]),
    )
    legend = ["## Placeholder legend", "", "| Placeholder | Type |", "| --- | --- |"]
    legend += [f"| {token} | {KIND_LABELS[kind]} |" for token, kind in used] or [
        "| (none) | |"
    ]

    header = [
        f"# Incident summary: alert {investigation.alert_id}",
        "",
        (
            "> **Redacted report.** Usernames, IP addresses and tenant IDs are replaced by placeholders such as "
            "`[[USER_001]]`. To see the real values on this machine, run `investigate-alert --reveal` on this file. "
            f"Never share `{MAP_NAME}`."
        ),
        "",
        f"- Run ID: `{run_id}`",
        f"- Alert ID: `{investigation.alert_id}`",
        f"- Model: `{model_name}`",
        f"- Written: {datetime.now(UTC).strftime('%Y-%m-%dT%H:%M:%SZ')}",
        "",
    ]
    return "\n".join([*header, *coverage, *body, *legend, ""])


def reveal(report_path: Path, map_path: Path | None = None) -> tuple[Path, int]:
    """Write a copy of the report with real values. Returns its path and the number of unknown placeholders.

    Refuses a map from another run, because decoding with the wrong map gives
    believable but wrong values.
    """
    report_path = Path(report_path)
    text = report_path.read_text(encoding="utf-8")
    match = _RUN_ID_RE.search(text)
    if match is None:
        raise RevealError(
            f"{report_path} has no run ID; it is not a report from this tool."
        )
    map_path = Path(map_path) if map_path else report_path.with_name(MAP_NAME)
    token_map = TokenMap.load(map_path)
    if token_map.run_id != match.group(1):
        raise RevealError(
            f"{map_path} belongs to run {token_map.run_id or '(none)'}, not to this report."
        )
    unknown = 0

    def real(token: re.Match[str]) -> str:
        nonlocal unknown
        value = token_map.value_for(token.group(0))
        if value is None:
            unknown += 1
            return token.group(0)
        return value

    revealed = TOKEN_RE.sub(real, text)
    revealed = revealed.replace(
        "> **Redacted report.**",
        "> **Revealed report: contains real values. Do not share.**",
    )
    out_path = report_path.with_name(REVEALED_NAME)
    write_private(out_path, revealed)
    return out_path, unknown
