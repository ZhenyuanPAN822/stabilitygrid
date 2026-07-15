#!/usr/bin/env python3
"""Run the StabilityGrid local command-map application."""

from __future__ import annotations

import argparse
import os
from typing import List, Optional

from app.http_app import WEB, build_server


def main(argv: Optional[List[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="StabilityGrid - financial-system stress and contagion lab")
    parser.add_argument("--host", default=os.environ.get("STABILITYGRID_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("STABILITYGRID_PORT", "8000")))
    args = parser.parse_args(argv)
    server = build_server(args.host, args.port)
    print("STABILITYGRID // FINANCIAL-SYSTEM STRESS & CONTAGION LAB")
    print("  serving %s" % WEB)
    print("  open    http://%s:%s/" % (args.host, args.port))
    print("  Ctrl-C to stop")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nshutting down")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
