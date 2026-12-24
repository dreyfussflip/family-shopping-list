"""Minimal WebAuthn (passkey / Face ID) verification - no external deps.

Supports platform authenticators with attestation "none" and ES256 / RS256 keys.
"""
from __future__ import annotations

import base64
import hashlib
import json
import struct

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa


class WebAuthnError(Exception):
    pass


def b64u_dec(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def b64u_enc(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


# ---- tiny CBOR decoder (enough for attestationObject + COSE keys) ----
def _cbor(data: bytes, i: int = 0):
    ib = data[i]
    major, info = ib >> 5, ib & 31
    i += 1
    if info < 24:
        val = info
    elif info == 24:
        val = data[i]; i += 1
    elif info == 25:
        val = struct.unpack(">H", data[i:i + 2])[0]; i += 2
    elif info == 26:
        val = struct.unpack(">I", data[i:i + 4])[0]; i += 4
    elif info == 27:
        val = struct.unpack(">Q", data[i:i + 8])[0]; i += 8
    else:
        raise WebAuthnError("Unsupported CBOR")
    if major == 0:
        return val, i
    if major == 1:
        return -1 - val, i
    if major == 2:
        return data[i:i + val], i + val
    if major == 3:
        return data[i:i + val].decode(), i + val
    if major == 4:
        out = []
        for _ in range(val):
            v, i = _cbor(data, i); out.append(v)
        return out, i
    if major == 5:
        out = {}
        for _ in range(val):
            k, i = _cbor(data, i)
            v, i = _cbor(data, i)
            out[k] = v
        return out, i
    if major == 7:
        return {20: False, 21: True, 22: None}.get(info), i
    raise WebAuthnError("Unsupported CBOR type")


def _cose_to_pem(cose: dict) -> tuple[str, int]:
    kty, alg = cose.get(1), cose.get(3)
    if kty == 2 and alg == -7:
        pub = ec.EllipticCurvePublicNumbers(
            int.from_bytes(cose[-2], "big"), int.from_bytes(cose[-3], "big"), ec.SECP256R1()
        ).public_key()
    elif kty == 3 and alg == -257:
        pub = rsa.RSAPublicNumbers(int.from_bytes(cose[-2], "big"), int.from_bytes(cose[-1], "big")).public_key()
    else:
        raise WebAuthnError("Unsupported key type")
    pem = pub.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
    return pem.decode(), alg


def _check_client_data(cdj: bytes, typ: str, challenge: bytes) -> str:
    cd = json.loads(cdj)
    if cd.get("type") != typ:
        raise WebAuthnError("Wrong type")
    if b64u_dec(cd.get("challenge", "")) != challenge:
        raise WebAuthnError("Challenge mismatch")
    origin = cd.get("origin", "")
    if not origin.startswith("https://"):
        raise WebAuthnError("Origin must be https")
    return origin


def _rp_id(origin: str) -> str:
    return origin[len("https://"):].split("/")[0].split(":")[0]


def _check_auth_data(ad: bytes, rp_id: str) -> tuple[int, int]:
    if ad[:32] != hashlib.sha256(rp_id.encode()).digest():
        raise WebAuthnError("RP mismatch")
    flags = ad[32]
    if not flags & 0x01 or not flags & 0x04:   # user present + user verified (Face ID)
        raise WebAuthnError("User not verified")
    return flags, struct.unpack(">I", ad[33:37])[0]


def verify_registration(client_data_b64: str, attestation_b64: str, challenge: bytes) -> dict:
    cdj = b64u_dec(client_data_b64)
    origin = _check_client_data(cdj, "webauthn.create", challenge)
    rp_id = _rp_id(origin)
    att, _ = _cbor(b64u_dec(attestation_b64))
    ad = att["authData"]
    flags, count = _check_auth_data(ad, rp_id)
    if not flags & 0x40:
        raise WebAuthnError("No credential data")
    cred_len = struct.unpack(">H", ad[53:55])[0]
    cred_id = ad[55:55 + cred_len]
    cose, _ = _cbor(ad, 55 + cred_len)
    pem, alg = _cose_to_pem(cose)
    return {"id": b64u_enc(cred_id), "pem": pem, "alg": alg, "rp_id": rp_id,
            "origin": origin, "count": count}


def verify_assertion(cred: dict, client_data_b64: str, auth_data_b64: str,
                     signature_b64: str, challenge: bytes) -> int:
    cdj = b64u_dec(client_data_b64)
    origin = _check_client_data(cdj, "webauthn.get", challenge)
    if origin != cred["origin"]:
        raise WebAuthnError("Origin mismatch")
    ad = b64u_dec(auth_data_b64)
    _, count = _check_auth_data(ad, cred["rp_id"])
    if count and cred.get("count") and count <= cred["count"]:
        raise WebAuthnError("Sign counter went backwards (cloned key?)")
    signed = ad + hashlib.sha256(cdj).digest()
    pub = serialization.load_pem_public_key(cred["pem"].encode())
    sig = b64u_dec(signature_b64)
    try:
        if cred["alg"] == -7:
            pub.verify(sig, signed, ec.ECDSA(hashes.SHA256()))
        else:
            pub.verify(sig, signed, padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature as err:
        raise WebAuthnError("Bad signature") from err
    return count