#!/usr/bin/env python3
"""Entry point for the Bureau service."""

import logging
import os
import sys
from pathlib import Path

from bureau.core.config import Config
from bureau.web.app import create_app
from tls_support import start_https_listener


def main():
    if sys.platform == "win32":
        # Agents inherit the bureau-root command.
        tools = Path(__file__).resolve().parent / "deploy" / "windows" / "bin"
        os.environ["PATH"] = f"{tools}{os.pathsep}{os.environ.get('PATH', '')}"
    config = Config.from_environment()
    app = create_app(config)
    logging.basicConfig(level=logging.ERROR)
    return start_https_listener(
        app, config.tls_dir, config.tls_port,
        cert_file=config.tls_cert_file, key_file=config.tls_key_file,
    )


if __name__ == "__main__":
    sys.exit(main())
