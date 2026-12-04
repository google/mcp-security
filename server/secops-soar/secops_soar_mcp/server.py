# Copyright 2025 Google LLC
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
"""Main entry point for the SOAR MCP server."""

import asyncio
import importlib.util
import sys
from pathlib import Path
from secops_soar_mcp import bindings
from mcp.server.fastmcp import FastMCP
from logger_utils import get_logger, setup_logging
from secops_soar_mcp.case_management import (
    register_tools as register_tools_case_management,
)
from secops_soar_mcp.utils.utils import normalize_integration_name
import argparse
import difflib

logger = get_logger(__name__)
mcp = FastMCP("SecOps SOAR")

register_tools_case_management(mcp)

parser = argparse.ArgumentParser(description="SecOps SOAR MCP Server")
parser.add_argument(
    "--integrations",
    help="Comma-separated list of integration names to enable (e.g., CSV,SiemplifyThreatFuse). If not provided, no integrations are enabled.",
)
parser.add_argument(
    "--verbose", action="store_true", help="Enable verbose (debug) logging"
)


MARKETPLACE_DIR = Path(__file__).parent.resolve() / "marketplace"


def warn_unknown_integrations(enabled_integrations: set) -> None:
    """Log a warning for each requested integration that matches no module."""
    if not MARKETPLACE_DIR.is_dir():
        # register_tools reports the missing directory itself.
        return
    available = {
        path.stem
        for path in MARKETPLACE_DIR.glob("*.py")
        if path.name != "__init__.py" and path.is_file()
    }
    for name in sorted(enabled_integrations - available):
        suggestions = difflib.get_close_matches(name, available, n=3)
        if suggestions:
            logger.warning(
                "Integration %r matches no module in %s and was not loaded. Did you mean: %s?",
                name,
                MARKETPLACE_DIR,
                ", ".join(suggestions),
            )
        else:
            logger.warning(
                "Integration %r matches no module in %s and was not loaded.",
                name,
                MARKETPLACE_DIR,
            )


def get_enabled_integrations_set(integrations_arg: str) -> set:
    """Get the set of enabled integrations from the command line arguments.

    Args:
        args: Parsed command line arguments."""
    enabled_integrations_set = set()
    if integrations_arg:
        integration_list = [
            normalized
            for name in integrations_arg.split(",")
            if (normalized := normalize_integration_name(name.strip()))
        ]
        if integration_list:
            enabled_integrations_set = set(integration_list)
            logger.info(
                "Found --integrations flag. Enabling only: %s", enabled_integrations_set
            )
            warn_unknown_integrations(enabled_integrations_set)
            return enabled_integrations_set
        else:
            logger.warning(
                "Received --integrations flag but the list was empty after parsing. No integrations are enabled."
            )
    else:
        logger.info("No --integrations flag provided. No integrations are enabled.")
    return set()


def _load_marketplace_module(module_name: str, py_file: Path):
    """Import a marketplace module from its file path.

    Loading by path works for filenames that contain dots (e.g.
    "tenable.io.py"), which an import name cannot express, and does not
    depend on the marketplace directory being on sys.path.
    """
    if module_name in sys.modules:
        return sys.modules[module_name]
    parent_name, _, child_name = module_name.rpartition(".")
    parent = importlib.import_module(parent_name)
    spec = importlib.util.spec_from_file_location(module_name, py_file)
    module = importlib.util.module_from_spec(spec)
    sys.modules[module_name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(module_name, None)
        raise
    # Bind the module on its package, as a regular import does.
    setattr(parent, child_name, module)
    return module


def register_tools(integrations_arg: str):
    """Register tools for the MCP server.

    Args:
        args: Parsed command line arguments."""
    enabled_integrations_set = get_enabled_integrations_set(integrations_arg)

    logger.info("Starting dynamic tool registration...")
    try:
        if MARKETPLACE_DIR.is_dir():
            logger.debug("Scanning for tools in: %s", MARKETPLACE_DIR)

            for py_file in MARKETPLACE_DIR.glob("*.py"):
                if py_file.name == "__init__.py" or not py_file.is_file():
                    continue

                module_stem = (
                    py_file.stem
                )  # The filename without .py (e.g., "csv")
                if module_stem not in enabled_integrations_set:
                    continue
                # Dots are not valid in a module name, so "tenable.io" is
                # loaded as "secops_soar_mcp.marketplace.tenable_io".
                module_import_path = f"secops_soar_mcp.marketplace.{module_stem.replace('.', '_')}"

                try:
                    logger.debug(
                        "  Attempting to import module: %s", module_import_path
                    )
                    module = _load_marketplace_module(module_import_path, py_file)
                except Exception as e:
                    logger.error(
                        "  * Failed to import module %s. Error: %s",
                        module_import_path,
                        e,
                        exc_info=True,
                    )
                    continue

                try:
                    if hasattr(module, "register_tools") and callable(
                        getattr(module, "register_tools")
                    ):
                        logger.info(
                            "    Found register_tools in %s. Registering...",
                            module_stem,
                        )
                        register_function = getattr(module, "register_tools")
                        register_function(mcp)
                        logger.debug(
                            "    Successfully called register_tools for %s.",
                            module_stem,
                        )
                    else:
                        logger.warning(
                            "    Module %s found, but it has no callable 'register_tools' function.",
                            module_stem,
                        )

                except Exception as e:
                    logger.error(
                        "  * Failed during registration call for module %s. Error: %s",
                        module_import_path,
                        e,
                        exc_info=True,
                    )

            logger.info("Finished scanning marketplace directory.")
        else:
            logger.warning(
                "Marketplace directory not found at %s. No tools dynamically registered.",
                MARKETPLACE_DIR,
            )

    except Exception as e:
        logger.error(
            "An unexpected error occurred during tool registration setup: %s",
            e,
            exc_info=True,
        )


async def main():
    """Main function."""
    args = parser.parse_args()
    setup_logging(args.verbose)
    logger.info("Starting SecOps SOAR MCP server")
    try:
        await bindings.bind()
        register_tools(args.integrations)
        await mcp.run_stdio_async()
    except Exception as e:
        logger.error("Error: %s", e)
    finally:
        await bindings.cleanup()


def run_main():
    """Entry point function that properly awaits the async main function."""
    return asyncio.run(main())


if __name__ == "__main__":
    asyncio.run(main())
