import hashlib
import json
import secrets
import struct

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec

from app.services.webauthn_service import b64url_encode


def _cbor_encode_bytes(b: bytes) -> bytes:
    n = len(b)
    if n < 24:
        return bytes([(2 << 5) | n]) + b
    if n < 256:
        return bytes([(2 << 5) | 24, n]) + b
    return bytes([(2 << 5) | 25]) + struct.pack(">H", n) + b


def _cbor_encode_text(s: str) -> bytes:
    b = s.encode("utf-8")
    n = len(b)
    if n < 24:
        return bytes([(3 << 5) | n]) + b
    return bytes([(3 << 5) | 24, n]) + b


def _cbor_encode_int(v: int) -> bytes:
    if v >= 0:
        if v < 24:
            return bytes([v])
        return bytes([24, v])
    val = -1 - v
    if val < 24:
        return bytes([(1 << 5) | val])
    return bytes([(1 << 5) | 24, val])


def _cbor_encode_map(items: list[tuple[bytes, bytes]]) -> bytes:
    n = len(items)
    header = bytes([(5 << 5) | n]) if n < 24 else bytes([(5 << 5) | 24, n])
    return header + b"".join(k + v for k, v in items)


def test_webauthn_passkey_lifecycle_and_theme_preference(client):
    # 1. Register and sign in student first (passkey registration requires verified session)
    reg_res = client.post(
        "/api/v1/auth/student/register",
        json={
            "email": "passkey.student@eyelock.edu",
            "password": "StrongPass123!",
            "full_name": "Passkey Student",
            "education_level": "Grade 12",
            "curriculum": "CBSE",
            "course": "Physics",
        },
    )
    assert reg_res.status_code == 201, reg_res.text
    token = reg_res.json()["access_token"]
    headers = {
        "Authorization": f"Bearer {token}",
        "Origin": "http://localhost:3000",
    }

    # Theme preference defaults to light and updates cleanly
    me_res = client.get("/api/v1/auth/me", headers=headers)
    assert me_res.status_code == 200
    assert me_res.json()["theme_preference"] == "light"

    theme_res = client.patch(
        "/api/v1/auth/theme-preference",
        headers=headers,
        json={"theme_preference": "dark"},
    )
    assert theme_res.status_code == 200
    assert theme_res.json()["theme_preference"] == "dark"

    bad_theme = client.patch(
        "/api/v1/auth/theme-preference",
        headers=headers,
        json={"theme_preference": "neon"},
    )
    assert bad_theme.status_code == 422

    # 2. Request registration options from server
    opt_res = client.post(
        "/api/v1/auth/webauthn/register/options",
        headers=headers,
        json={"rp_id": "localhost"},
    )
    assert opt_res.status_code == 200, opt_res.text
    reg_opts = opt_res.json()
    challenge = reg_opts["challenge"]

    # 3. Synthesize real ECDSA P-256 keypair and WebAuthn attestationObject
    private_key = ec.generate_private_key(ec.SECP256R1())
    pub_nums = private_key.public_key().public_numbers()
    x_bytes = pub_nums.x.to_bytes(32, "big")
    y_bytes = pub_nums.y.to_bytes(32, "big")
    cose_key_bytes = _cbor_encode_map(
        [
            (_cbor_encode_int(1), _cbor_encode_int(2)),  # kty: EC2
            (_cbor_encode_int(3), _cbor_encode_int(-7)),  # alg: ES256
            (_cbor_encode_int(-1), _cbor_encode_int(1)),  # crv: P-256
            (_cbor_encode_int(-2), _cbor_encode_bytes(x_bytes)),
            (_cbor_encode_int(-3), _cbor_encode_bytes(y_bytes)),
        ]
    )

    cred_id = secrets.token_bytes(32)
    rp_hash = hashlib.sha256(b"localhost").digest()
    flags = 0x01 | 0x40  # UP + AT
    sign_count = 1
    aaguid = b"\x00" * 16
    auth_data = rp_hash + struct.pack(">BIB", flags, sign_count, 0)[:-1]
    # Exact struct: 32 (rpIdHash) + 1 (flags) + 4 (signCount) + 16 (aaguid) + 2 (credLen)
    auth_data = (
        rp_hash
        + bytes([flags])
        + struct.pack(">I", sign_count)
        + aaguid
        + struct.pack(">H", len(cred_id))
        + cred_id
        + cose_key_bytes
    )

    attestation_obj = _cbor_encode_map(
        [
            (_cbor_encode_text("fmt"), _cbor_encode_text("none")),
            (_cbor_encode_text("authData"), _cbor_encode_bytes(auth_data)),
        ]
    )
    client_data_reg = json.dumps(
        {
            "type": "webauthn.create",
            "challenge": challenge,
            "origin": "http://localhost:3000",
        }
    ).encode("utf-8")

    verify_reg_res = client.post(
        "/api/v1/auth/webauthn/register/verify",
        headers=headers,
        json={
            "raw_id": b64url_encode(cred_id),
            "client_data_json": b64url_encode(client_data_reg),
            "attestation_object": b64url_encode(attestation_obj),
            "device_name": "Chrome Windows Hello",
            "transports": ["internal"],
        },
    )
    assert verify_reg_res.status_code == 201, verify_reg_res.text
    cred_record = verify_reg_res.json()
    assert cred_record["device_name"] == "Chrome Windows Hello"

    # List registered passkeys
    list_res = client.get("/api/v1/auth/webauthn/credentials", headers=headers)
    assert list_res.status_code == 200
    assert len(list_res.json()) == 1

    # 4. Login via passkey challenge + ECDSA signature
    login_opt_res = client.post(
        "/api/v1/auth/webauthn/login/options",
        headers={"Origin": "http://localhost:3000"},
        json={"email": "passkey.student@eyelock.edu", "role": "student", "rp_id": "localhost"},
    )
    assert login_opt_res.status_code == 200, login_opt_res.text
    login_challenge = login_opt_res.json()["challenge"]

    client_data_login = json.dumps(
        {
            "type": "webauthn.get",
            "challenge": login_challenge,
            "origin": "http://localhost:3000",
        }
    ).encode("utf-8")
    login_auth_data = rp_hash + bytes([0x01]) + struct.pack(">I", 2)
    signed_payload = login_auth_data + hashlib.sha256(client_data_login).digest()
    signature = private_key.sign(signed_payload, ec.ECDSA(hashes.SHA256()))

    # Wrong role should fail with 403
    wrong_role = client.post(
        "/api/v1/auth/webauthn/login/verify",
        json={
            "raw_id": b64url_encode(cred_id),
            "client_data_json": b64url_encode(client_data_login),
            "authenticator_data": b64url_encode(login_auth_data),
            "signature": b64url_encode(signature),
            "role": "parent",
        },
    )
    assert wrong_role.status_code == 403

    login_verify = client.post(
        "/api/v1/auth/webauthn/login/verify",
        json={
            "raw_id": b64url_encode(cred_id),
            "client_data_json": b64url_encode(client_data_login),
            "authenticator_data": b64url_encode(login_auth_data),
            "signature": b64url_encode(signature),
            "role": "student",
        },
    )
    assert login_verify.status_code == 200, login_verify.text
    assert login_verify.json()["user"]["email"] == "passkey.student@eyelock.edu"
    assert login_verify.json()["user"]["theme_preference"] == "dark"

    # Challenge replay must fail (already consumed)
    replay_res = client.post(
        "/api/v1/auth/webauthn/login/verify",
        json={
            "raw_id": b64url_encode(cred_id),
            "client_data_json": b64url_encode(client_data_login),
            "authenticator_data": b64url_encode(login_auth_data),
            "signature": b64url_encode(signature),
            "role": "student",
        },
    )
    assert replay_res.status_code == 400

    # Rollback sign_count (cloned authenticator) must fail
    login_opt_2 = client.post(
        "/api/v1/auth/webauthn/login/options",
        headers={"Origin": "http://localhost:3000"},
        json={"email": "passkey.student@eyelock.edu", "role": "student", "rp_id": "localhost"},
    ).json()
    client_data_2 = json.dumps(
        {
            "type": "webauthn.get",
            "challenge": login_opt_2["challenge"],
            "origin": "http://localhost:3000",
        }
    ).encode("utf-8")
    stale_auth_data = rp_hash + bytes([0x01]) + struct.pack(">I", 1)
    sig_2 = private_key.sign(
        stale_auth_data + hashlib.sha256(client_data_2).digest(),
        ec.ECDSA(hashes.SHA256()),
    )
    cloned_res = client.post(
        "/api/v1/auth/webauthn/login/verify",
        json={
            "raw_id": b64url_encode(cred_id),
            "client_data_json": b64url_encode(client_data_2),
            "authenticator_data": b64url_encode(stale_auth_data),
            "signature": b64url_encode(sig_2),
            "role": "student",
        },
    )
    assert cloned_res.status_code == 401

    # Delete passkey cleanly
    del_res = client.delete(
        f"/api/v1/auth/webauthn/credentials/{cred_record['id']}",
        headers=headers,
    )
    assert del_res.status_code == 200
    assert client.get("/api/v1/auth/webauthn/credentials", headers=headers).json() == []
