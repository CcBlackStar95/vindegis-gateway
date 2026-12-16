#!/usr/bin/env python3
"""Backward-compatible wrapper for the packaged Vindegis client bridge.

The implementation lives in :mod:`vindegis_client`; install the package with
``pip install .`` (or use the ``vindegis-client`` console script).
"""

from vindegis_client.cli import main

if __name__ == "__main__":
    main()
