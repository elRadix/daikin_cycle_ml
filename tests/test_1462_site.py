"""Offline provisioning checks with ephemeral keys, a fake local socket and fake HA."""
import asyncio
import json
import time
from unittest.mock import AsyncMock, MagicMock

import pytest
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from scripts import p1p2_site as site
from tests.test_1462_p1p2_gateway import SCOPE, TOPIC, mqtt_frame


async def test_provisioned_site(tmp_path, monkeypatch):
    def protected(name, data):
        path = tmp_path / name
        path.write_bytes(data)
        path.chmod(0o600)
        return str(path)

    signer, supervisor = Ed25519PrivateKey.generate(), Ed25519PrivateKey.generate()
    config = dict(scope=SCOPE, bridge="bridge0", timezone="UTC", physical_review=True,
                  websocket="wss://ha.invalid/api/websocket", expires=time.time()+300,
                  authority_socket=str(tmp_path / "authority"),
                  authority_key=supervisor.public_key().public_bytes_raw().hex(),
                  public_key=signer.public_key().public_bytes_raw().hex(),
                  key_file=protected("key", signer.private_bytes_raw()), token_file=protected("token", b"fixture"))
    monkeypatch.setenv("P1P2_SITE", protected("site", json.dumps(config).encode()))
    session = MagicMock()
    session.__aenter__.return_value = session
    ws = AsyncMock()
    session.ws_connect.return_value.__aenter__.return_value = ws
    monkeypatch.setattr(site, "ClientSession", lambda: session)
    ws.receive_json.side_effect = [{"type": "auth_required"}, {"type": "auth_ok"}]
    mode = "ok"

    transport = MagicMock()
    monkeypatch.setattr(site, "socket", transport)
    client = transport.socket.return_value.__enter__.return_value

    def reply(_size):
        request = json.loads(client.sendall.call_args.args[0])
        if mode == "replay":
            request["challenge"] = "previous"
        raw = json.dumps(dict(**request, measured=time.time(), permitted=False, exclusive=True,
                              settled=True, disinfection_clear=True)).encode()
        key = signer if mode == "wrong" else supervisor
        signature = key.sign(b"DCM-authority-v1\0" + raw).hex().encode()
        return signature + b" " + raw + b"\n"

    client.makefile.return_value.__enter__.return_value.readline.side_effect = reply
    async with site.gateway() as gateway:
        assert gateway.topic == TOPIC
        gateway.start()
        gateway.reporter.publish = AsyncMock(return_value={"received": 1})
        now = int(time.time())
        await gateway.receive(mqtt_frame(now-1, budget=33), now)
        await gateway.receive(mqtt_frame(now), now)
        assert gateway.reporter.publish.call_args.args[0]["permitted"] is False
        diagnostics = gateway.diagnostics()
        assert diagnostics["budget"] == 33 and diagnostics["report_age_s"] is not None
        assert SCOPE["binding"] not in json.dumps(diagnostics)
        for mode, error in (("replay", ValueError), ("wrong", InvalidSignature)):
            with pytest.raises(error):
                await asyncio.to_thread(gateway.authority)
    for change in ({"physical_review": False}, {"expires": 0}, {"bridge": "+"},
                   {"websocket": "ws://ha.invalid/api/websocket"}, {"authority_key": config["public_key"]}):
        protected("site", json.dumps(config | change).encode())
        with pytest.raises(ValueError):
            async with site.gateway():
                pytest.fail("unreviewed gateway started")
    (tmp_path / "key").chmod(0o644)
    with pytest.raises(ValueError):
        site.private(config["key_file"])
