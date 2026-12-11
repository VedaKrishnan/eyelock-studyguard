import base64
import hashlib
import json
import secrets
import struct
from datetime import datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from fastapi import HTTPException, status
from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.core.security import create_access_token
from app.models.user import PasskeyCredential, User, UserRole, WebAuthnChallenge
from app.schemas.auth import AuthTokenResponse, PasskeyCredentialOut, UserOut

CHALLENGE_TTL_SECONDS = 300


def b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def b64url_decode(data: str) -> bytes:
    cleaned = data.strip()
    pad_len = (-len(cleaned)) % 4
    try:
        return base64.urlsafe_b64decode(cleaned + ("=" * pad_len))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid base64url encoding in WebAuthn payload",
        ) from exc


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _decode_cbor_item(buf: memoryview, offset: int) -> tuple[Any, int]:
    if offset >= len(buf):
        raise ValueError("Unexpected end of CBOR payload")
    initial = buf[offset]
    offset += 1
    major = initial >> 5
    addl = initial & 0x1F

    def read_arg(a: int, pos: int) -> tuple[int, int]:
        if a < 24:
            return a, pos
        if a == 24:
            return buf[pos], pos + 1
        if a == 25:
            return struct.unpack_from(">H", buf, pos)[0], pos + 2
        if a == 26:
            return struct.unpack_from(">I", buf, pos)[0], pos + 4
        if a == 27:
            return struct.unpack_from(">Q", buf, pos)[0], pos + 8
        raise ValueError(f"Unsupported CBOR additional info {a}")

    if major == 0:
        val, offset = read_arg(addl, offset)
        return val, offset
    if major == 1:
        val, offset = read_arg(addl, offset)
        return -1 - val, offset
    if major == 2:
        length, offset = read_arg(addl, offset)
        end = offset + length
        if end > len(buf):
            raise ValueError("Truncated CBOR byte string")
        return bytes(buf[offset:end]), end
    if major == 3:
        length, offset = read_arg(addl, offset)
        end = offset + length
        if end > len(buf):
            raise ValueError("Truncated CBOR text string")
        return bytes(buf[offset:end]).decode("utf-8"), end
    if major == 4:
        length, offset = read_arg(addl, offset)
        arr = []
        for _ in range(length):
            item, offset = _decode_cbor_item(buf, offset)
            arr.append(item)
        return arr, offset
    if major == 5:
        length, offset = read_arg(addl, offset)
        mapping: dict[Any, Any] = {}
        for _ in range(length):
            k, offset = _decode_cbor_item(buf, offset)
            v, offset = _decode_cbor_item(buf, offset)
            mapping[k] = v
        return mapping, offset
    if major == 6:
        _, offset = read_arg(addl, offset)
        return _decode_cbor_item(buf, offset)
    if major == 7:
        if addl == 20:
            return False, offset
        if addl == 21:
            return True, offset
        if addl in (22, 23):
            return None, offset
        raise ValueError(f"Unsupported CBOR simple/float value {addl}")
    raise ValueError(f"Unsupported CBOR major type {major}")


def decode_cbor(raw: bytes) -> tuple[Any, int]:
    try:
        return _decode_cbor_item(memoryview(raw), 0)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Malformed CBOR data in WebAuthn payload: {exc}",
        ) from exc


def resolve_rp_id(origin_header: str | None, requested_rp_id: str | None = None) -> str:
    candidate = (requested_rp_id or "").strip().lower()
    origin_host = ""
    if origin_header:
        parsed = urlparse(origin_header.strip())
        origin_host = (parsed.hostname or "").strip().lower()
    if candidate:
        if ":" in candidate or "/" in candidate or " " in candidate:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid Relying Party ID format",
            )
        if origin_host and origin_host != candidate and not origin_host.endswith("." + candidate):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="WebAuthn rp_id does not match request origin",
            )
        return candidate
    if origin_host:
        return origin_host
    return "localhost"


def _validate_client_data(
    *,
    db: Session,
    client_data_bytes: bytes,
    expected_type: str,
    flow: str,
    user_id: UUID | None = None,
) -> tuple[WebAuthnChallenge, dict[str, Any]]:
    try:
        client_data = json.loads(client_data_bytes.decode("utf-8"))
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid WebAuthn clientDataJSON",
        ) from exc

    if client_data.get("type") != expected_type:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unexpected WebAuthn ceremony type",
        )

    challenge_str = str(client_data.get("challenge") or "")
    challenge_row = db.scalar(
        select(WebAuthnChallenge).where(
            WebAuthnChallenge.challenge == challenge_str,
            WebAuthnChallenge.flow == flow,
        )
    )
    now = datetime.now(timezone.utc)
    if (
        challenge_row is None
        or challenge_row.used
        or _as_utc(challenge_row.expires_at) <= now
        or (user_id is not None and challenge_row.user_id != user_id)
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="WebAuthn challenge is missing, expired, or already used",
        )

    origin = str(client_data.get("origin") or "")
    parsed_origin = urlparse(origin)
    origin_host = (parsed_origin.hostname or "").strip().lower()
    rp_id = challenge_row.rp_id.lower()
    if not origin_host or (origin_host != rp_id and not origin_host.endswith("." + rp_id)):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="WebAuthn origin does not match Relying Party ID",
        )
    if parsed_origin.scheme != "https" and origin_host not in {"localhost", "127.0.0.1", "::1"}:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="WebAuthn requires HTTPS (except on localhost)",
        )

    challenge_row.used = True
    return challenge_row, client_data


def _cose_key_to_pem(cose_key: Any) -> tuple[str, int]:
    if not isinstance(cose_key, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid COSE public key structure",
        )
    kty = cose_key.get(1)
    alg = int(cose_key.get(3) or -7)

    if kty == 2 and alg == -7:
        crv = cose_key.get(-1)
        x_bytes = cose_key.get(-2)
        y_bytes = cose_key.get(-3)
        if crv != 1 or not isinstance(x_bytes, bytes) or not isinstance(y_bytes, bytes):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unsupported EC2 curve or missing coordinates in passkey",
            )
        x = int.from_bytes(x_bytes, "big")
        y = int.from_bytes(y_bytes, "big")
        pub_key = ec.EllipticCurvePublicNumbers(x, y, ec.SECP256R1()).public_key()
    elif kty == 3 and alg == -257:
        n_bytes = cose_key.get(-1)
        e_bytes = cose_key.get(-2)
        if not isinstance(n_bytes, bytes) or not isinstance(e_bytes, bytes):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid RSA modulus or exponent in passkey",
            )
        n = int.from_bytes(n_bytes, "big")
        e = int.from_bytes(e_bytes, "big")
        pub_key = rsa.RSAPublicNumbers(e, n).public_key()
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported WebAuthn key algorithm (kty={kty}, alg={alg})",
        )

    pem = pub_key.public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("utf-8")
    return pem, alg


def create_registration_options(
    db: Session,
    *,
    user: User,
    origin_header: str | None,
    requested_rp_id: str | None = None,
) -> dict[str, Any]:
    rp_id = resolve_rp_id(origin_header, requested_rp_id)
    now = datetime.now(timezone.utc)
    db.execute(
        delete(WebAuthnChallenge).where(WebAuthnChallenge.expires_at < now)
    )
    challenge = b64url_encode(secrets.token_bytes(32))
    db.add(
        WebAuthnChallenge(
            challenge=challenge,
            user_id=user.id,
            flow="register",
            rp_id=rp_id,
            expires_at=now + timedelta(seconds=CHALLENGE_TTL_SECONDS),
        )
    )
    existing_creds = list(
        db.scalars(select(PasskeyCredential).where(PasskeyCredential.user_id == user.id)).all()
    )
    db.commit()
    return {
        "challenge": challenge,
        "rp": {"name": "EyeLock StudyGuard", "id": rp_id},
        "user": {
            "id": b64url_encode(user.id.bytes),
            "name": user.email,
            "displayName": user.full_name,
        },
        "pubKeyCredParams": [
            {"type": "public-key", "alg": -7},
            {"type": "public-key", "alg": -257},
        ],
        "timeout": 60000,
        "attestation": "none",
        "authenticatorSelection": {
            "residentKey": "preferred",
            "userVerification": "preferred",
        },
        "excludeCredentials": [
            {
                "type": "public-key",
                "id": cred.credential_id,
                **({"transports": [t for t in cred.transports.split(",") if t]} if cred.transports else {}),
            }
            for cred in existing_creds
        ],
    }


def verify_registration(
    db: Session,
    *,
    user: User,
    raw_id: str,
    client_data_json: str,
    attestation_object: str,
    device_name: str,
    transports: list[str],
) -> PasskeyCredentialOut:
    client_data_bytes = b64url_decode(client_data_json)
    challenge_row, _ = _validate_client_data(
        db=db,
        client_data_bytes=client_data_bytes,
        expected_type="webauthn.create",
        flow="register",
        user_id=user.id,
    )

    att_bytes = b64url_decode(attestation_object)
    att_obj, _ = decode_cbor(att_bytes)
    if not isinstance(att_obj, dict) or not isinstance(att_obj.get("authData"), bytes):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Malformed WebAuthn attestationObject",
        )
    auth_data: bytes = att_obj["authData"]
    if len(auth_data) < 55:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Attestation authData too short",
        )

    expected_rp_hash = hashlib.sha256(challenge_row.rp_id.encode("utf-8")).digest()
    if auth_data[:32] != expected_rp_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="WebAuthn rpIdHash mismatch",
        )

    flags = auth_data[32]
    if not (flags & 0x01) or not (flags & 0x40):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Authenticator did not confirm user presence and credential data",
        )

    sign_count = int.from_bytes(auth_data[33:37], "big")
    cred_id_len = int.from_bytes(auth_data[53:55], "big")
    cred_start = 55
    cred_end = cred_start + cred_id_len
    if cred_end >= len(auth_data):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Missing COSE public key in WebAuthn attestation",
        )
    attested_cred_id = auth_data[cred_start:cred_end]
    supplied_raw_id = b64url_decode(raw_id)
    if attested_cred_id != supplied_raw_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Credential ID mismatch in WebAuthn registration",
        )

    cose_key, _ = decode_cbor(auth_data[cred_end:])
    public_key_pem, alg = _cose_key_to_pem(cose_key)
    cred_id_b64 = b64url_encode(attested_cred_id)

    existing = db.scalar(
        select(PasskeyCredential).where(PasskeyCredential.credential_id == cred_id_b64)
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This passkey is already registered",
        )

    clean_transports = ",".join(
        t.strip().lower()[:30] for t in transports if t.strip()
    )[:200]
    record = PasskeyCredential(
        user_id=user.id,
        credential_id=cred_id_b64,
        public_key_pem=public_key_pem,
        cose_alg=alg,
        sign_count=sign_count,
        device_name=(device_name.strip() or "Browser Passkey")[:120],
        transports=clean_transports,
    )
    db.add(record)
    db.commit()
    db.refresh(record)
    return PasskeyCredentialOut.model_validate(record)


def create_login_options(
    db: Session,
    *,
    email: str | None,
    expected_role: UserRole | None,
    origin_header: str | None,
    requested_rp_id: str | None = None,
) -> dict[str, Any]:
    rp_id = resolve_rp_id(origin_header, requested_rp_id)
    now = datetime.now(timezone.utc)
    allow_credentials: list[dict[str, Any]] = []
    target_user_id: UUID | None = None

    if email and email.strip():
        user = db.scalar(select(User).where(User.email == email.strip().lower()))
        if user is None or not user.is_active:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No active account found for that email address",
            )
        if expected_role is not None and user.role != expected_role:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"This email belongs to a {user.role.value} account",
            )
        target_user_id = user.id
        creds = list(
            db.scalars(select(PasskeyCredential).where(PasskeyCredential.user_id == user.id)).all()
        )
        if not creds:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="No passkey registered for this account. Sign in with password and register a passkey first.",
            )
        allow_credentials = [
            {
                "type": "public-key",
                "id": c.credential_id,
                **({"transports": [t for t in c.transports.split(",") if t]} if c.transports else {}),
            }
            for c in creds
        ]

    challenge = b64url_encode(secrets.token_bytes(32))
    db.add(
        WebAuthnChallenge(
            challenge=challenge,
            user_id=target_user_id,
            flow="login",
            rp_id=rp_id,
            expires_at=now + timedelta(seconds=CHALLENGE_TTL_SECONDS),
        )
    )
    db.commit()

    return {
        "challenge": challenge,
        "rpId": rp_id,
        "timeout": 60000,
        "userVerification": "preferred",
        "allowCredentials": allow_credentials,
    }


def verify_login(
    db: Session,
    *,
    raw_id: str,
    client_data_json: str,
    authenticator_data: str,
    signature: str,
    expected_role: UserRole | None = None,
) -> AuthTokenResponse:
    cred_id_b64 = b64url_encode(b64url_decode(raw_id))
    cred = db.scalar(
        select(PasskeyCredential).where(PasskeyCredential.credential_id == cred_id_b64)
    )
    if cred is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unrecognized passkey credential. Sign in with your password instead.",
        )

    user = db.get(User, cred.user_id)
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User account is inactive or pending email verification",
        )
    if expected_role is not None and user.role != expected_role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"Passkey belongs to a {user.role.value} account, not a {expected_role.value} account",
        )

    client_data_bytes = b64url_decode(client_data_json)
    challenge_row, _ = _validate_client_data(
        db=db,
        client_data_bytes=client_data_bytes,
        expected_type="webauthn.get",
        flow="login",
        user_id=None,
    )
    if challenge_row.user_id is not None and challenge_row.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Passkey credential does not match the requested account",
        )

    auth_data_bytes = b64url_decode(authenticator_data)
    if len(auth_data_bytes) < 37:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Authenticator data too short",
        )
    expected_rp_hash = hashlib.sha256(challenge_row.rp_id.encode("utf-8")).digest()
    if auth_data_bytes[:32] != expected_rp_hash:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="WebAuthn rpIdHash mismatch",
        )
    if not (auth_data_bytes[32] & 0x01):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Authenticator did not verify user presence",
        )

    new_sign_count = int.from_bytes(auth_data_bytes[33:37], "big")
    if (cred.sign_count > 0 or new_sign_count > 0) and new_sign_count <= cred.sign_count:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Passkey sign counter anomaly detected. Please sign in with your password.",
        )

    sig_bytes = b64url_decode(signature)
    signed_payload = auth_data_bytes + hashlib.sha256(client_data_bytes).digest()
    pub_key = serialization.load_pem_public_key(cred.public_key_pem.encode("utf-8"))

    try:
        if isinstance(pub_key, ec.EllipticCurvePublicKey):
            pub_key.verify(sig_bytes, signed_payload, ec.ECDSA(hashes.SHA256()))
        elif isinstance(pub_key, rsa.RSAPublicKey):
            pub_key.verify(sig_bytes, signed_payload, padding.PKCS1v15(), hashes.SHA256())
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Unsupported stored passkey type",
            )
    except InvalidSignature as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Passkey cryptographic signature verification failed",
        ) from exc

    cred.sign_count = max(cred.sign_count, new_sign_count)
    cred.last_used_at = datetime.now(timezone.utc)
    db.commit()
    db.refresh(user)

    token = create_access_token(
        user.id,
        user.role.value,
        token_version=int(getattr(user, "token_version", 1) or 1),
    )
    return AuthTokenResponse(access_token=token, user=UserOut.model_validate(user))


def list_passkeys(db: Session, user_id: UUID) -> list[PasskeyCredentialOut]:
    rows = list(
        db.scalars(
            select(PasskeyCredential)
            .where(PasskeyCredential.user_id == user_id)
            .order_by(PasskeyCredential.created_at.desc())
        ).all()
    )
    return [PasskeyCredentialOut.model_validate(row) for row in rows]


def delete_passkey(db: Session, user_id: UUID, credential_record_id: UUID) -> dict[str, Any]:
    row = db.scalar(
        select(PasskeyCredential).where(
            PasskeyCredential.id == credential_record_id,
            PasskeyCredential.user_id == user_id,
        )
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Passkey not found")
    db.delete(row)
    db.commit()
    return {"deleted": True, "id": str(credential_record_id)}
