#!/usr/bin/env python3
from __future__ import annotations

import argparse
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from internal.kaos_host_native_mcp import (
    build_host_native_mcp_transport,
    load_host_native_mcp_config,
)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="kaos-mcp-stdio-host-native",
        description="Serve the separately opted-in read-only Kaos host-native MCP path.",
    )
    parser.add_argument(
        "--config",
        required=True,
        type=Path,
        help="Explicit host-operator JSON config for the opt-in read-only Scribe path.",
    )
    args = parser.parse_args(argv)

    try:
        config = load_host_native_mcp_config(args.config)
        transport = build_host_native_mcp_transport(ROOT, config)
    except (OSError, TypeError, ValueError) as exc:
        print(f"KAOS_HOST_NATIVE_MCP_STARTUP=FAIL:{exc}", file=sys.stderr)
        return 2
    return transport.serve_stdio()


if __name__ == "__main__":
    raise SystemExit(main())
