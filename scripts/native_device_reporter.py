"""Gateway integration helper. Supply a dedicated, authenticated HA WebSocket and independent hardware records."""
from __future__ import annotations

import asyncio
import json
import time
from itertools import count


class Reporter:
    """One trusted installation scope on a dedicated, already authenticated connection."""

    def __init__(self, socket, scope, signer, first_id=1):
        self.socket = socket
        self.scope = scope
        self.signer = signer
        self.ids = count(first_id)
        self.lock = asyncio.Lock()
        self.pending = {}
        self.drills = {}

    def observe_incident(self, binding, kind, measured, *, resolved=False, safe=False):
        """Trusted gateway callback for a fault or conditional edit and its verified outcome.

        Never infer a successful response from silence. A new incident revokes
        the earlier result until the independent observer verifies recovery.
        """
        if (binding != self.scope["binding"] or kind not in ("stop", "override", "outage", "restart", "stale", "edit_refused")
                or type(measured) not in (int, float) or not 0 < measured <= time.time()):
            raise ValueError("invalid incident")
        if resolved is False:
            self.drills.pop(kind, None)
            self.pending[kind] = measured
        elif resolved is True and kind in self.pending and measured > self.pending[kind]:
            del self.pending[kind]
            if safe is True:
                self.drills[kind] = measured
        else:
            raise ValueError("unmatched incident")

    async def request(self, **fields):
        number = next(self.ids)
        async with asyncio.timeout(10):
            await self.socket.send_json(dict(id=number, type="daikin_cycle_ml/native_device",
                                             entry_id=self.scope["entry"], feature=self.scope["feature"], **fields))
            response = await self.socket.receive_json()
        if response["type"] != "result" or response["id"] != number or not response["success"]:
            raise RuntimeError(response.get("error", "unexpected relay response"))
        return response["result"]

    async def publish(self, event):
        """Call only from the trusted receive path. Never sign a channel supplied by a caller."""
        async with self.lock:
            record = dict(event)
            if (record.pop("binding") != self.scope["binding"] or record.pop("source") != self.scope["source"]
                    or record["cached"] is not False or not 0 <= time.time()-record["measured"] <= 120
                    or "channel" in record or "drills" in record):
                raise ValueError("untrusted device observation")
            channel = await self.request()
            if channel["scope"] != self.scope:
                raise ValueError("installation changed")
            if self.pending or self.drills:
                record["drills"] = self.drills.copy()
            packet = json.dumps(dict(record, channel=channel), allow_nan=False, separators=(",", ":"))
            signature = self.signer.sign(b"DCM-device-v1\0" + packet.encode())
            result = await self.request(packet=packet, signature=signature.hex())
            if result["received"] != record["sequence"]:
                raise RuntimeError("unconfirmed delivery")
            return result
