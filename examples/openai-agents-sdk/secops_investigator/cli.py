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
"""investigate-alert: investigate one Chronicle alert with the OpenAI Agents SDK."""

import argparse
import asyncio
import os
import subprocess
import sys
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from agents import set_tracing_disabled
from agents.mcp import MCPServerStdio

from redacting_gateway.gateway import Config
from redacting_gateway.redaction import TokenMap

from . import pipeline, report

EXIT_SUCCESS, EXIT_PROBLEMS, EXIT_PARTIAL, EXIT_FAILED = 0, 3, 4, 5
EXIT_CODES = {"SUCCESS": EXIT_SUCCESS, "PARTIAL": EXIT_PARTIAL, "FAILED": EXIT_FAILED}
# Variables the gateway needs. The agent process passes nothing else, so
# OPENAI_API_KEY never reaches the gateway or GTI.
GATEWAY_ENV = (
    "CHRONICLE_PROJECT_ID",
    "CHRONICLE_CUSTOMER_ID",
    "CHRONICLE_REGION",
    "VT_APIKEY",
    "GTI_MCP_COMMAND",
    "GOOGLE_APPLICATION_CREDENTIALS",
    "CLOUDSDK_CONFIG",
    "HTTPS_PROXY",
    "HTTP_PROXY",
    "NO_PROXY",
)
DEFAULT_OUT_DIR = Path.home() / ".secops-investigations"


def make_run_dir(out_dir: Path, run_id: str) -> Path:
    """Create a new directory for this run, readable by the owner only."""
    out_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
    run_dir = out_dir / f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}-{run_id[:8]}"
    run_dir.mkdir(mode=0o700)
    run_dir.chmod(0o700)
    return run_dir


def gateway_server(
    run_dir: Path, run_id: str, *, demo: bool, use_gti: bool
) -> MCPServerStdio:
    args = ["-m", "redacting_gateway.gateway", "--map", str(run_dir / report.MAP_NAME)]
    args += ["--log", str(run_dir / "gateway.log"), "--run-id", run_id]
    args += ["--demo"] * demo + ["--no-gti"] * (not use_gti)
    return MCPServerStdio(
        params={
            "command": sys.executable,
            "args": args,
            "env": {
                name: os.environ[name] for name in GATEWAY_ENV if name in os.environ
            },
        },
        # An explicit name keeps the command line, which can hold a local
        # path, out of SDK logs.
        name="secops-gateway",
        cache_tools_list=True,
        client_session_timeout_seconds=150,
        tool_filter=pipeline.tool_filter,
    )


async def run(
    args: argparse.Namespace,
    models: dict[str, Any],
    model_name: str,
    secrets: dict[str, str],
) -> int:
    run_id = uuid.uuid4().hex
    run_dir = make_run_dir(args.out_dir, run_id)
    journal = pipeline.Journal(run_dir / "journal.jsonl")
    journal.write(
        event="run_start", run_id=run_id, alert_id=args.alert_id, model=model_name
    )
    print(
        f"Run {run_id[:8]}: tracing off, OpenAI response storage off. Output: {run_dir}",
        file=sys.stderr,
    )
    async with gateway_server(
        run_dir, run_id, demo=args.demo, use_gti=not args.no_gti
    ) as server:
        investigation = await pipeline.investigate(
            server,
            args.alert_id,
            models,
            map_path=run_dir / report.MAP_NAME,
            secrets=secrets,
            journal=journal,
            max_iocs=args.max_iocs,
            use_gti=not args.no_gti,
        )
    map_path = run_dir / report.MAP_NAME
    token_map = (
        TokenMap.load(map_path) if map_path.exists() else TokenMap(run_id=run_id)
    )
    report_path = run_dir / report.REPORT_NAME
    report.write_private(
        report_path, report.render(investigation, run_id, model_name, token_map)
    )
    journal.write(event="run_end", status=investigation.status)
    print(f"{investigation.status}: {report_path}", file=sys.stderr)
    return EXIT_CODES[investigation.status]


def check(use_gti: bool) -> int:
    """Check the OpenAI settings and the gateway setup without any model call."""
    problems = [
        f"{name}_MISSING: Set {name}."
        for name in ("OPENAI_API_KEY", "OPENAI_MODEL")
        if not os.environ.get(name)
    ]
    command = [sys.executable, "-m", "redacting_gateway.gateway", "--check"] + [
        "--no-gti"
    ] * (not use_gti)
    env = {
        name: os.environ[name]
        for name in (*GATEWAY_ENV, "PATH", "HOME")
        if name in os.environ
    }
    gateway = subprocess.run(command, env=env, check=False)
    for problem in problems:
        print(problem, file=sys.stderr)
    return EXIT_PROBLEMS if problems or gateway.returncode else EXIT_SUCCESS


def main(argv: list[str] | None = None) -> int:
    # Tracing would send tool inputs and outputs to OpenAI; it is off for every run.
    set_tracing_disabled(True)
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--alert-id", help="Chronicle alert to investigate.")
    mode.add_argument(
        "--demo",
        action="store_true",
        help="Run on synthetic data with scripted models; no keys.",
    )
    mode.add_argument(
        "--reveal",
        type=Path,
        metavar="REPORT",
        help="Write a copy of a report with real values.",
    )
    mode.add_argument("--check", action="store_true", help="Check the setup and exit.")
    parser.add_argument(
        "--map", type=Path, help="Token map for --reveal (default: next to the report)."
    )
    parser.add_argument(
        "--out-dir",
        type=Path,
        default=DEFAULT_OUT_DIR,
        help="Where run directories go.",
    )
    parser.add_argument(
        "--max-iocs", type=int, default=10, help="Most indicators to enrich with GTI."
    )
    parser.add_argument(
        "--no-gti", action="store_true", help="Skip Google Threat Intelligence."
    )
    args = parser.parse_args(argv)

    if args.reveal:
        try:
            out_path, unknown = report.reveal(args.reveal, args.map)
        except (OSError, ValueError, report.RevealError) as error:
            print(f"REVEAL_FAILED: {error}", file=sys.stderr)
            return EXIT_PROBLEMS
        note = f" ({unknown} placeholder(s) had no real value)" if unknown else ""
        print(
            f"Revealed copy: {out_path}{note}. It contains real values; do not share it.",
            file=sys.stderr,
        )
        return EXIT_SUCCESS
    if args.check:
        return check(not args.no_gti)
    if args.demo:
        from redacting_gateway.demo import ALERT_ID, CONFIG

        from .demo_models import demo_models

        args.alert_id = ALERT_ID
        return asyncio.run(
            run(args, demo_models(), "demo (scripted)", CONFIG.tenant_labels)
        )

    missing = [
        name for name in ("OPENAI_API_KEY", "OPENAI_MODEL") if not os.environ.get(name)
    ]
    if missing:
        for name in missing:
            print(f"{name}_MISSING: Set {name}.", file=sys.stderr)
        return EXIT_PROBLEMS
    model_name = os.environ["OPENAI_MODEL"]
    models = dict.fromkeys(pipeline.SECTION_TITLES, model_name)
    return asyncio.run(
        run(args, models, model_name, Config.from_env(dict(os.environ)).tenant_labels)
    )


if __name__ == "__main__":
    sys.exit(main())
