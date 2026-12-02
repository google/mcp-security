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
"""Scripted models for --demo runs and tests: no OpenAI key, no network.

Each script reads the placeholders from what the model was actually sent,
so it works whatever numbers the gateway assigns.
"""

import json
import re
from typing import Any

from agents.testing import (
    ModelCall,
    ModelStep,
    ScriptedModel,
    assistant_message,
    function_call,
)

from redacting_gateway.demo import ALERT
from redacting_gateway.redaction import TOKEN_RE

from .pipeline import EVIDENCE, HASH_RE, LATERAL, SUMMARY, THREAT_INTEL, text_of

HOST = ALERT["principal"]["hostname"]


def _strings(value: Any):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for item in value.values():
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif hasattr(value, "model_dump"):
        yield from _strings(value.model_dump())


def _sent(call: ModelCall) -> str:
    """All the text the model was sent."""
    return "\n".join(_strings(call.input))


def _tokens(text: str, kind: str) -> list[str]:
    return list(
        dict.fromkeys(m.group(0) for m in TOKEN_RE.finditer(text) if m.group(1) == kind)
    )


def _tool_outputs(call: ModelCall) -> list[dict[str, Any]]:
    outputs = []
    for item in call.input if isinstance(call.input, list) else []:
        if isinstance(item, dict) and item.get("type") == "function_call_output":
            text = text_of(item.get("output", ""))
            try:
                outputs.append(json.loads(text))
            except ValueError:
                outputs.append({"status": "UNPARSED"})
    return outputs


def _answer(**fields: Any) -> list[Any]:
    return [assistant_message(json.dumps(fields))]


def _calls(*calls: tuple[str, dict[str, Any]]) -> list[Any]:
    return [
        function_call(name, args, call_id=f"call_{n}")
        for n, (name, args) in enumerate(calls, 1)
    ]


def _evidence_answer(call: ModelCall) -> list[Any]:
    text = _sent(call)
    external = _tokens(text, "IP_EXT")
    hashes = list(dict.fromkeys(h.lower() for h in HASH_RE.findall(text)))
    observations = [f"cmd.exe on {HOST} started powershell.exe with a download cradle."]
    if external:
        observations.append(
            f"{HOST} connected to {external[0]} on port 80 right after the alert."
        )
    if hashes:
        observations.append(
            f"A file with SHA-256 {hashes[0]} was written to a user Temp folder."
        )
    return _answer(
        summary=f"PowerShell on {HOST} downloaded and wrote a payload.",
        observations=observations,
        indicators=external + hashes,
    )


def _lateral_answer(call: ModelCall) -> list[Any]:
    text = _sent(call)
    internal = _tokens(text, "IP_INT")
    users = _tokens(text, "USER")
    user = users[0] if users else "the alert's user"
    target = internal[-1] if internal else "another host"
    return _answer(
        summary=f"high: {user} logged on from {HOST} to {target} nine minutes after the alert.",
        observations=[
            f"Network logon by {user} from {HOST} to FS-02 ({target}).",
            f"{user} is in Domain Admins and had 3 alerts in 30 days.",
        ],
        indicators=["FS-02", *(users[:1])],
    )


def _threat_intel_calls(call: ModelCall) -> list[Any]:
    listed = re.findall(r"^- (.+)$", _sent(call), re.MULTILINE)
    calls = []
    for item in listed:
        if TOKEN_RE.fullmatch(item):
            calls.append(("get_ip_address_report", {"ip_address": item}))
        elif HASH_RE.fullmatch(item):
            calls.append(("get_file_report", {"hash": item}))
    return _calls(*calls)


def _threat_intel_answer(call: ModelCall) -> list[Any]:
    observations, malicious = [], []
    for output in _tool_outputs(call):
        result = output.get("result") or {}
        indicator = (
            result.get("id", "an indicator")
            if isinstance(result, dict)
            else "an indicator"
        )
        verdict = (
            (result.get("attributes") or {}).get("verdict")
            if isinstance(result, dict)
            else None
        )
        if output.get("status") == "OK" and verdict:
            observations.append(f"{indicator}: {verdict}.")
            if verdict == "malicious":
                malicious.append(indicator)
        else:
            observations.append(f"{indicator}: lookup status {output.get('status')}.")
    return _answer(
        summary=f"{len(malicious)} indicator(s) are known malicious.",
        observations=observations,
        indicators=malicious,
    )


def _summary_answer(call: ModelCall) -> list[Any]:
    text = _sent(call)
    users, external = _tokens(text, "USER"), _tokens(text, "IP_EXT")
    hashes = list(dict.fromkeys(h.lower() for h in HASH_RE.findall(text)))
    attribution = [f"{ip} served the PowerShell payload." for ip in external[:1]]
    attribution += [f"{h} is the downloaded payload." for h in hashes[:1]]
    containment = [f"Isolate {HOST}."]
    containment += [
        f"Reset credentials and review sessions for {user}." for user in users[:1]
    ]
    containment += [f"Block {ip} at the egress proxy." for ip in external[:1]]
    return _answer(
        severity="high",
        summary=f"A PowerShell download cradle on {HOST} fetched a malicious payload, followed by a network logon to a file server.",
        ioc_attribution=attribution,
        containment=containment,
    )


def _lateral_calls(call: ModelCall) -> list[Any]:
    users = _tokens(_sent(call), "USER")
    return _calls(
        ("summarize_entity", {"value": users[0] if users else HOST}),
        (
            "udm_search",
            {
                "query": f'metadata.event_type = "USER_LOGIN" AND principal.hostname = "{HOST}"'
            },
        ),
        ("list_security_alerts", {}),
    )


def demo_models() -> dict[str, ScriptedModel]:
    """One scripted model per agent of the pipeline."""
    evidence_calls = _calls(
        *(
            (
                "udm_search",
                {
                    "query": f'principal.hostname = "{HOST}" AND metadata.event_type = "{kind}"'
                },
            )
            for kind in ("PROCESS_LAUNCH", "NETWORK_CONNECTION", "FILE_CREATION")
        )
    )
    return {
        EVIDENCE: ScriptedModel([evidence_calls, ModelStep.respond(_evidence_answer)]),
        LATERAL: ScriptedModel(
            [ModelStep.respond(_lateral_calls), ModelStep.respond(_lateral_answer)]
        ),
        THREAT_INTEL: ScriptedModel(
            [
                ModelStep.respond(_threat_intel_calls),
                ModelStep.respond(_threat_intel_answer),
            ]
        ),
        SUMMARY: ScriptedModel([ModelStep.respond(_summary_answer)]),
    }
