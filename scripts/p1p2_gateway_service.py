"""Run the read-only P1/P2 relay with an explicitly provisioned site authority.

The site factory is trusted local code. It owns the independent authority,
reviewed scope, signed key and authenticated HA session; there is deliberately
no default factory, simulated provider, or Home Assistant-state fallback.
"""
from __future__ import annotations

import argparse
import asyncio
import importlib
import os
import re
import ssl
import sys
from typing import Any

from scripts.p1p2_gateway import OffsetGateway, serve

_FACTORY = re.compile(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*:[A-Za-z_]\w*\Z")
_BROKER = re.compile(r"[A-Za-z0-9][A-Za-z0-9.-]{0,252}\Z")


def site_factory(spec: str) -> Any:
    """Only a specifically named trusted local module may supply a site."""
    if not _FACTORY.fullmatch(spec):
        raise ValueError("a local module:factory is required")
    module, name = spec.split(":")
    factory = getattr(importlib.import_module(module), name)
    if not callable(factory):
        raise ValueError("site factory is not callable")
    return factory


def mqtt_client(ca_file: str | None) -> Any:
    """A dedicated subscriber with verified TLS; never anonymous or plaintext."""
    from paho.mqtt import client as mqtt  # pylint: disable=import-outside-toplevel

    username = os.environ.get("P1P2_MQTT_USERNAME")
    password = os.environ.get("P1P2_MQTT_PASSWORD")
    if not username or not password:
        raise ValueError("a dedicated read-only MQTT principal is required")
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, reconnect_on_failure=False)
    client.username_pw_set(username, password)
    client.tls_set_context(ssl.create_default_context(cafile=ca_file))
    client.tls_insecure_set(False)
    return client


async def run(provider: str, broker: str, port: int = 8883, ca_file: str | None = None) -> None:
    """Keep the trusted provider alive only for the lifetime of the subscription."""
    if not _BROKER.fullmatch(broker) or not 1 <= port <= 65535:
        raise ValueError("a broker hostname and TLS port are required")
    client = mqtt_client(ca_file)
    # The factory must return an async context manager, not arbitrary event
    # records. It provisions the existing gateway and closes its socket/key
    # provider on exit; the gateway still verifies every individual receipt.
    async with site_factory(provider)() as gateway:
        if not isinstance(gateway, OffsetGateway):
            raise ValueError("site factory must supply an independent offset gateway")
        await serve(gateway, client, broker, port)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--provider", required=True, help="Trusted local module:factory (required)")
    parser.add_argument("--broker", required=True, help="MQTT broker hostname")
    parser.add_argument("--port", type=int, default=8883)
    parser.add_argument("--ca-file", help="Optional private CA bundle")
    args = parser.parse_args(argv)
    try:
        asyncio.run(run(args.provider, args.broker, args.port, args.ca_file))
    except KeyboardInterrupt:
        return 0
    except Exception:  # pylint: disable=broad-exception-caught
        # An integration error could include connection credentials, the
        # scope or private installation identifiers. Never print it.
        print("P1/P2 gateway stopped: check local provider and TLS subscription", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
