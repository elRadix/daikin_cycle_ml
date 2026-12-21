"""Provision a single reviewed P1/P2 gateway from private local files.

The separately operated safety authority signs a fresh challenge for each
offset. No HA state or incoming MQTT data can substitute for its decision.
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import re
import secrets
import socket
import stat
import time
from contextlib import asynccontextmanager
from zoneinfo import ZoneInfo

from aiohttp import ClientSession
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from yarl import URL

from scripts.native_device_reporter import Reporter
from scripts.p1p2_gateway import AuthorityEvidence, OffsetGateway


def private(path):
    """Reject symlinks, group/world access and non-local ownership."""
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077:
            raise ValueError("private owner-only file required")
        data = stream.read(65537)
        if len(data) > 65536:
            raise ValueError("oversized provisioning file")
        return data


def authority(config, key):
    """Ask the independent local supervisor for current facts on one binding."""
    challenge = secrets.token_hex(32)
    request = dict(binding=config["scope"]["binding"], challenge=challenge)
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
        client.settimeout(1)
        client.connect(config["authority_socket"])
        client.sendall(json.dumps(request).encode() + b"\n")
        with client.makefile("rb") as reader:
            line = reader.readline(4097)
    if len(line) > 4096 or not line.endswith(b"\n"):
        raise ValueError("invalid authority response")
    signature, payload = line[:-1].split(b" ", 1)
    key.verify(bytes.fromhex(signature.decode("ascii")), b"DCM-authority-v1\0" + payload)
    result = json.loads(payload)
    if result.pop("challenge") != challenge or result["binding"] != request["binding"]:
        raise ValueError("authority challenge mismatch")
    return AuthorityEvidence(**result)


@asynccontextmanager
async def gateway():
    """Never import permissions, keys or alternate routes from the HA socket."""
    config = json.loads(private(os.environ["P1P2_SITE"]))
    scope = config["scope"]
    endpoint = URL(config["websocket"])
    if (endpoint.scheme != "wss" or not endpoint.host or endpoint.user is not None
            or endpoint.path != "/api/websocket" or endpoint.query or endpoint.fragment
            or not re.fullmatch(r"[A-Za-z0-9_-]+", config["bridge"])
            or config["physical_review"] is not True or not math.isfinite(config["expires"])
            or time.time() >= config["expires"]):
        raise ValueError("unreviewed or expired P1/P2 provisioning")
    signer = Ed25519PrivateKey.from_private_bytes(private(config["key_file"]))
    public = signer.public_key().public_bytes_raw()
    verifier = Ed25519PublicKey.from_public_bytes(bytes.fromhex(config["authority_key"]))
    if public.hex() != config["public_key"] or public == verifier.public_bytes_raw():
        raise ValueError("distinct pinned keys required")

    def current():
        facts = authority(config, verifier)
        return facts if time.time() < config["expires"] else None

    async with ClientSession() as session, session.ws_connect(endpoint, max_msg_size=65536) as ws:
        async with asyncio.timeout(10):
            if (await ws.receive_json())["type"] != "auth_required":
                raise ValueError("unexpected handshake")
            await ws.send_json(dict(type="auth", access_token=private(config["token_file"]).decode().strip()))
            if (await ws.receive_json())["type"] != "auth_ok":
                raise ValueError("authentication failed")
        yield OffsetGateway(Reporter(ws, scope, signer), "P1P2/R/P1P2MQTT/" + config["bridge"],
                            ZoneInfo(config["timezone"]), current)
