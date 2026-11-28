"""Local patch, loaded automatically by Python at startup (PYTHONPATH=/patch).

The Deebot U2's ESP firmware offers only RSA-key-exchange AES suites over TLS 1.2
(AES256-SHA256, AES128-SHA256, ...). amqtt builds its listener context with
ssl.create_default_context(), whose cipher list requires ECDHE/DHE, so the robot's
handshake dies before MQTT starts. Widen the list to also allow kRSA+AES.

Remove once upstream eco-sunshine/amqtt sets the ciphers itself.
"""
import ssl

CIPHERS = ("ECDH+AESGCM:ECDH+CHACHA20:ECDH+AES:DHE+AES:kRSA+AESGCM:kRSA+AES"
           ":!aNULL:!eNULL:!aDSS:!SHA1:!AESCCM")


def _patch() -> None:
    try:
        from amqtt.broker import Broker
    except Exception:  # not the bridge process (e.g. pip): nothing to patch
        return
    orig = Broker._create_ssl_context

    def _create_ssl_context(listener):  # type: ignore[no-untyped-def]
        ctx: ssl.SSLContext = orig(listener)
        ctx.set_ciphers(CIPHERS)
        return ctx

    Broker._create_ssl_context = staticmethod(_create_ssl_context)


_patch()
