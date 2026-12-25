"""HPKE base mode (RFC 9180 §5.1), DHKEM(X25519, HKDF-SHA256), export only."""

from symmetric import hkdf_expand, hkdf_extract, x25519, x25519_public

KEM_SUITE = b"KEM" + (0x0020).to_bytes(2, "big")
HPKE_SUITE = b"HPKE" + b"".join(i.to_bytes(2, "big") for i in (0x0020, 0x0001, 0x0003))


def _extract(suite, salt, label, ikm):
    return hkdf_extract(salt, b"HPKE-v1" + suite + label + ikm)


def _expand(suite, prk, label, info, length):
    return hkdf_expand(prk, length.to_bytes(2, "big") + b"HPKE-v1" + suite + label + info, length)


def _shared_secret(dh, enc, public):
    eae = _extract(KEM_SUITE, b"", b"eae_prk", dh)
    return _expand(KEM_SUITE, eae, b"shared_secret", enc + public, 32)


def encapsulate(ephemeral, public):
    enc = x25519_public(ephemeral)
    return enc, _shared_secret(x25519(ephemeral, public), enc, public)


def decapsulate(enc, private):
    """The shared secret, or None for an all-zero DH result (RFC 9180 §7.1.4)."""
    dh = x25519(private, enc)
    return _shared_secret(dh, enc, x25519_public(private)) if any(dh) else None


def key_schedule(shared_secret, info, label, length):
    """One output of KeySchedule for mode_base."""
    context = b"\0" + _extract(HPKE_SUITE, b"", b"psk_id_hash", b"")
    context += _extract(HPKE_SUITE, b"", b"info_hash", info)
    secret = _extract(HPKE_SUITE, shared_secret, b"secret", b"")
    return _expand(HPKE_SUITE, secret, label, context, length)


def export(shared_secret, info, exporter_context, length=32):
    secret = key_schedule(shared_secret, info, b"exp", 32)
    return _expand(HPKE_SUITE, secret, b"sec", exporter_context, length)
