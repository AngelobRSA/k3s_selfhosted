"""Local patches for the Deebot U2 (class ipzjy0, fw 1.4.7), loaded automatically by
Python at startup (PYTHONPATH=/patch). Each patch is independent and logs once.

Found by recording the real Ecovacs cloud <-> robot traffic (2026-11-29):

1. TLS: the U2's ESP firmware offers only kRSA AES suites over TLS 1.2. amqtt's
   listener uses ssl.create_default_context() (ECDHE/DHE only) -> handshake fails.
2. Sender realm: the robot silently ignores p2p commands unless the sender realm in
   the topic is "ecosys" (the cloud sends as HelperMQClientId-.../ecosys/1234).
   eco-sunshine sends as bridge/bumper/bridge.
3. Dialect: the U2 uses `clean {act,type}` (not clean_V2 {act,mode,content}) and
   `getCleanInfo` (not getCleanInfo_V2). No positioning (getPos_V2 is dropped).
4. Replies: getChargeState -> {"isCharging": 0|1} (eco-sunshine expects {"mode": ...});
   getLifeSpan -> [{"type","left","total"}] (eco-sunshine expects {type: left}).

Remove each once upstream eco-sunshine handles it.
"""
import logging
import ssl

log = logging.getLogger("u2-patch")

CIPHERS = ("ECDH+AESGCM:ECDH+CHACHA20:ECDH+AES:DHE+AES:kRSA+AESGCM:kRSA+AES"
           ":!aNULL:!eNULL:!aDSS:!SHA1:!AESCCM")
SENDER = "bridge/ecosys/1234"   # {user}/{realm}/{resource}; realm must be "ecosys"


def _patch_tls() -> None:
    from amqtt.broker import Broker
    orig = Broker._create_ssl_context

    def _create_ssl_context(listener):  # type: ignore[no-untyped-def]
        ctx: ssl.SSLContext = orig(listener)
        ctx.set_ciphers(CIPHERS)
        return ctx

    Broker._create_ssl_context = staticmethod(_create_ssl_context)


def _patch_sender() -> None:
    from eco_sunshine import mqtt_transport as mt

    def command_topic(did, command, request_id):  # type: ignore[no-untyped-def]
        return (f"iot/p2p/{command}/{SENDER}/"
                f"{did.sn}/{did.device_class}/{did.resource}/q/{request_id}/j")

    mt.command_topic = command_topic   # looked up as a module global at call time


def _patch_request_ids() -> None:
    """5. Request IDs: the cloud uses 4-char IDs (e.g. "rgdK"); eco-sunshine uses 16 hex
    chars, which the U2 never answers (and they seem to stall it, so short-ID commands
    arriving at the same time get dropped too). mqtt_transport only uses
    uuid.uuid4().hex[:16] for request IDs, so swap its `uuid` for a 4-char generator."""
    import secrets
    import string
    import types
    from eco_sunshine import mqtt_transport as mt

    alphabet = string.ascii_letters + string.digits
    mt.uuid = types.SimpleNamespace(
        uuid4=lambda: types.SimpleNamespace(hex="".join(secrets.choice(alphabet) for _ in range(4))))


def _unwrap(p):  # type: ignore[no-untyped-def]
    """U2 envelope {"body":{"code","msg","data"},"header":{...}} -> eco-sunshine's flat
    {"ret":"ok", **data}. Lists (getLifeSpan) become {type: left}; other lists are kept
    under "items". Anything not in that envelope passes through unchanged."""
    if not (isinstance(p, dict) and isinstance(p.get("body"), dict) and "header" in p):
        return p
    body = p["body"]
    code = body.get("code", 0)
    if code not in (0, None):
        return {"ret": "fail", "errno": code, "debug": body.get("msg")}
    data = body.get("data")
    if isinstance(data, list):
        if all(isinstance(d, dict) and "type" in d and "left" in d for d in data):
            data = {d["type"]: d["left"] for d in data}
        else:
            data = {"items": data}
    return {"ret": "ok", **(data if isinstance(data, dict) else {})}


def _patch_envelope() -> None:
    """6. Reply envelope: eco-sunshine expects flat replies ({"ret":"ok","value":95});
    the U2 wraps every reply and report in {"body":{"code","msg","data"},"header"}.
    mqtt_transport parses with json.loads in exactly one place (_on_message), so give
    the module a json whose loads() unwraps."""
    import json
    import types
    from eco_sunshine import mqtt_transport as mt

    mt.json = types.SimpleNamespace(loads=lambda s: _unwrap(json.loads(s)),
                                    dumps=json.dumps, JSONDecodeError=json.JSONDecodeError)


def _patch_dialect() -> None:
    from eco_sunshine.mqtt_commander import MqttCommander
    orig = MqttCommander._fire

    def _fire(self, cmd, params=None):  # type: ignore[no-untyped-def]
        if cmd == "clean_V2" and isinstance(params, dict):
            act = params.get("act")
            new = {"act": act}
            if act == "start":
                content = params.get("content") or {}
                new["type"] = content.get("type") or "auto"
            return orig(self, "clean", new)
        if cmd == "getCleanInfo_V2":
            return orig(self, "getCleanInfo", params)
        if cmd == "getPos_V2":
            return None   # the U2 has no positioning; it never answers this
        return orig(self, cmd, params)

    MqttCommander._fire = _fire


def _patch_replies() -> None:
    from eco_sunshine.robot import RobotState
    orig = RobotState.update_report

    def update_report(self, name, data):  # type: ignore[no-untyped-def]
        n = RobotState._canon_name(name)
        if n == "lifeSpan" and isinstance(data, list):
            data = {d["type"]: d["left"] for d in data
                    if isinstance(d, dict) and "type" in d and "left" in d}
        elif n == "cleanInfo" and isinstance(data, dict) and data.get("state") == "goCharging" \
                and not (data.get("cleanState") or {}).get("motionState"):
            data = dict(data, state="going")   # eco-sunshine maps "going" -> returning
        elif n == "chargeState" and isinstance(data, dict) and "isCharging" in data \
                and "mode" not in data:
            data = dict(data, mode="slot_charging" if data["isCharging"] else "idle")
        return orig(self, name, data)

    RobotState.update_report = update_report


for _p in (_patch_tls, _patch_sender, _patch_request_ids, _patch_envelope, _patch_dialect,
           _patch_replies):
    try:
        _p()
    except Exception as e:  # not the bridge process (e.g. pip), or upstream changed
        log.warning("%s not applied: %r", _p.__name__, e)
