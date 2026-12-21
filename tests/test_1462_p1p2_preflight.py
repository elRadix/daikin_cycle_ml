import unittest
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from scripts.p1p2_preflight import capture_mqtt, classify, crc8

TOPIC = "P1P2/R/P1P2MQTT/bridge0"


def event(raw, kind="T", **attrs):
    stamp = "  0.041:" if kind == "T" else ""
    data = raw + bytes([crc8(raw)])
    return dict(topic=TOPIC, payload=f"R {kind}{stamp} {data.hex().upper()}", retain=False, **attrs)


class TestPreflight(unittest.TestCase):
    def test_upstream_examples(self):
        # Documented upstream examples (not field recordings from this site).
        for payload in ("R T  0.160: 0000100001010000000014000000000800000F00003D0029", "R T  0.041: 00001115660000000000000B"):
            self.assertEqual(classify(dict(topic=TOPIC, payload=payload, retain=False), TOPIC).kind, "other_bus_frame")

    def test_offset_signed_magnitude(self):
        for raw, value in ((0, 0), (3, 3), (0x19, -9)):
            frame = bytes.fromhex("000014") + bytes(8) + bytes([raw]) + bytes(6)
            result = classify(event(frame), TOPIC)
            self.assertEqual((result.kind, result.value), ("heating_offset_candidate", value))

    def test_retained_echo_wrong_topic_crc(self):
        frame = bytes.fromhex("000014") + bytes(15)
        valid = event(frame)
        for changed, expected in (({"retain": True}, "retained_or_duplicate"), ({"topic": "P1P2/W/P1P2MQTT/bridge0"}, "wrong_topic"), ({"dup": True}, "retained_or_duplicate"), ({"payload": valid["payload"][:-2] + "FF"}, "invalid_crc")):
            self.assertEqual(classify(valid | changed, TOPIC).kind, expected)
        self.assertEqual(classify(event(frame, "P"), TOPIC).kind, "other_pseudo_frame")

    def test_budget_not_bus_readback(self):
        frame = bytes.fromhex("00000F00006400") + bytes(16)
        result = classify(event(frame, "P"), TOPIC)
        self.assertEqual((result.kind, result.value), ("bridge_budget_candidate", 100))
        self.assertEqual(classify(event(frame, "T"), TOPIC).kind, "other_bus_frame")


    def test_stock_timestamp_and_dst(self):
        frame = bytes.fromhex("000014") + bytes(15)
        item = event(frame)
        zone = ZoneInfo("Europe/Brussels")
        for stamp, arrival, expected in (
            ("2026-12-21 08:00:00", "2026-12-21T07:00:01Z", "recent"),
            ("2026-12-21 08:00:00", "2026-12-21T07:00:31Z", "stale"),
            ("2026-12-21 08:00:00", "2026-12-21T06:59:55Z", "future"),
            ("2026-10-25 02:30:00", "2026-10-25T01:30:00Z", "ambiguous_or_nonexistent"),
            ("2026-03-29 02:30:00", "2026-03-29T01:30:00Z", "ambiguous_or_nonexistent"),
            ("2026-02-31 08:00:00", "2026-02-28T07:00:01Z", "invalid"),
        ):
            result = classify(item | {"payload": item["payload"].replace("R ", "R" + stamp + " ", 1), "received_at": arrival}, TOPIC, zone)
            self.assertEqual(result.timestamp_status, expected)
            self.assertEqual(result.kind, "heating_offset_candidate" if expected == "recent" else "unusable_timestamp")
        self.assertEqual(classify(item | {"payload": item["payload"].replace("R ", "RESPuptime        21 ", 1), "received_at": "2026-12-21T07:00:01Z"}, TOPIC, zone).timestamp_status, "unverified")

    def test_truncated_budget_and_echo(self):
        frame = bytes.fromhex("00000F00006400")
        self.assertEqual(classify(event(frame, "P"), TOPIC).kind, "other_pseudo_frame")
        self.assertEqual(classify(event(bytes.fromhex("000014") + bytes(9)), TOPIC).kind, "unsupported_offset_length")
        received = event(bytes.fromhex("000014") + bytes(15))
        self.assertEqual(classify(received | {"payload": received["payload"].replace("R T", "R D")}, TOPIC).kind, "unsupported_envelope")


    def test_cooling_offset_is_a_separate_bus_signal(self):
        frame = bytearray(bytes.fromhex("000014") + bytes(15))
        frame[11] = 1
        for raw, expected in ((4, 4), (0x14, -4), (0, 0), (0x1B, None)):
            frame[12] = raw
            result = classify(event(bytes(frame)), TOPIC)
            self.assertEqual((result.kind, result.value), ("heating_offset_candidate", 1))
            self.assertEqual(dict(result.signals).get("cooling_offset_k"), expected)
        self.assertEqual(classify(event(bytes(frame), "P"), TOPIC).signals, ())

    def test_dashboard_signals_are_separate_from_mode_and_target(self):
        frame = bytearray(bytes.fromhex("000010") + bytes(20))
        frame[3] = 1  # global enable does not establish a room request
        frame[4] = 1  # heating request, room flag not set
        frame[10:12] = bytes([20, 5])
        frame[13] = 4  # only actual quiet-active flag, not selector preference
        frame[20] = 2  # DHW boost (not DHW demand)
        frame[21:23] = bytes([53, 0])
        result = classify(event(bytes(frame)), TOPIC)
        self.assertEqual(dict(result.signals), {
            "global_enable_observed": 1, "heating_request_observed": 1,
            "room_on_observed": 0, "quiet_active_observed": 1,
            "dhw_boost_observed": 1, "room_target_deci_c": 205,
            "dhw_requested_target_deci_c": 530,
        })
        self.assertEqual(classify(event(bytes(frame), "P"), TOPIC).signals, ())
        self.assertEqual(classify(event(bytes(frame[:-1])), TOPIC).signals, ())
        frame[11] = 10
        frame[22] = 10
        self.assertNotIn("room_target_deci_c", dict(classify(event(bytes(frame)), TOPIC).signals))
        self.assertNotIn("dhw_requested_target_deci_c", dict(classify(event(bytes(frame)), TOPIC).signals))
        frame[20] = 0
        self.assertEqual(dict(classify(event(bytes(frame)), TOPIC).signals)["dhw_boost_observed"], 0)

    def test_dhw_indoor_response_is_not_controller_request(self):
        frame = bytes.fromhex("400010") + bytes(4) + bytes([53, 5]) + bytes(14)
        result = classify(event(frame), TOPIC)
        self.assertEqual(dict(result.signals), {"dhw_reply_target_deci_c": 535})
        self.assertEqual(classify(event(bytes.fromhex("400013") + frame[3:]), TOPIC).signals, ())
        self.assertEqual(classify(event(frame[:-4]), TOPIC).signals, ())
        self.assertEqual(classify(event(frame, "P"), TOPIC).signals, ())
        invalid = bytes.fromhex("400010") + bytes(4) + bytes([20, 5]) + bytes(14)
        self.assertEqual(classify(event(invalid), TOPIC).signals, ())

    def test_field_firmware_space_before_timestamp_and_real_packet_shapes(self):
        # Synthetic frames with the E-series lengths and envelope observed
        # in a live 0.9.58rc34 deployment; no private capture is persisted.
        zone = ZoneInfo("Europe/Brussels")
        frames = ((bytes.fromhex("000014") + bytes(8) + bytes([2, 3]) + bytes(10), "T",
                   "heating_offset_candidate", 2),
                  (bytes.fromhex("00000F") + bytes([0, 0, 92]) + bytes(17), "P",
                   "bridge_budget_candidate", 92))
        for frame, kind, expected, value in frames:
            item = event(frame, kind)
            item["payload"] = item["payload"].replace("R ", "R 2026-12-21 08:00:00 ", 1)
            item["received_at"] = "2026-12-21T07:00:01Z"
            result = classify(item, TOPIC, zone)
            self.assertEqual((result.kind, result.value, result.timestamp_status), (expected, value, "recent"))
            self.assertEqual(result.measured, 1797836400.0)

    def test_passive_capture_accepts_receive_not_retained(self):
        class FakeMQTT:
            def connect_async(self, host, port, keepalive):
                self.peer = (host, port, keepalive)

            def subscribe(self, topic, qos):
                self.subscription = (topic, qos)
                return (0, 1)

            def loop_start(self):
                ok = SimpleNamespace(is_failure=False)
                self.on_connect(self, None, None, ok, None)
                self.on_subscribe(self, None, 1, [ok], None)
                frame = event(bytes.fromhex("000014") + bytes(15))
                message = SimpleNamespace(topic=TOPIC, payload=frame["payload"].encode(), retain=False, dup=False)
                self.on_message(self, None, message)
                message.retain = True
                self.on_message(self, None, message)

            def disconnect(self):
                self.closed = True

            def loop_stop(self):
                self.stopped = True

        client = FakeMQTT()  # No publish method, even in the fixture.
        summary = capture_mqtt(client, "broker.example", 8883, TOPIC, 0, None)
        self.assertEqual(client.subscription, (TOPIC, 0))
        self.assertTrue(client.closed and client.stopped)
        self.assertTrue(summary["healthy_receive_path"])
        self.assertFalse(summary["can_write"])
        self.assertEqual(summary["counts"]["heating_offset_candidate"], 1)
        self.assertEqual(summary["counts"]["retained_or_duplicate"], 1)

    def test_capture_disconnect_fails_closed(self):
        class FailedMQTT:
            def connect_async(self, *_args, **_kwargs):
                pass

            def loop_start(self):
                self.on_disconnect(self, None, None, SimpleNamespace(is_failure=True), None)

            def disconnect(self):
                pass

            def loop_stop(self):
                pass

        summary = capture_mqtt(FailedMQTT(), "broker.example", 8883, TOPIC, 0, None)
        self.assertFalse(summary["healthy_receive_path"])
        self.assertFalse(summary["can_write"])
        self.assertEqual(summary["mqtt_health"]["unexpected_disconnects"], 1)


if __name__ == "__main__":
    unittest.main()
