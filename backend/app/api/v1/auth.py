from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.security import create_access_token, get_current_user
from app.models.user import DeviceToken, User, UserRole
from app.schemas.auth import (
    AccountDeleteRequest,
    AuthTokenResponse,
    ChangePasswordRequest,
    DeviceStatusUpdateRequest,
    DeviceTokenRegisterRequest,
    FirebaseVerifyRequest,
    FirebaseVerifyResponse,
    FirebaseStudentRegisterRequest,
    ForgotPasswordOtpRequest,
    ForgotPasswordResetRequest,
    LoginRequest,
    NotificationPreferencesOut,
    NotificationPreferencesUpdate,
    ParentRegisterRequest,
    PasskeyCredentialOut,
    StudentOtpPendingResponse,
    StudentOtpResendRequest,
    StudentOtpVerifyRequest,
    StudentRegisterRequest,
    StudentRegistrationResponse,
    ThemePreferenceUpdateRequest,
    UserOut,
    WebAuthnLoginOptionsRequest,
    WebAuthnLoginVerifyRequest,
    WebAuthnOptionsRequest,
    WebAuthnRegisterVerifyRequest,
)
from app.services.auth_service import (
    authenticate_user,
    change_user_password,
    delete_user_account_permanently,
    logout_user_all_devices,
    register_parent,
    register_firebase_student,
    request_password_reset_otp_async,
    request_student_registration_otp_async,
    resend_student_registration_otp_async,
    reset_password_with_otp,
    verify_student_registration_otp,
)
from app.services.fcm_service import (
    get_or_create_notification_preferences,
    is_firebase_configured,
    sync_device_realtime_status,
    verify_firebase_id_token,
)
from app.services.webauthn_service import (
    create_login_options,
    create_registration_options,
    delete_passkey,
    list_passkeys,
    verify_login,
    verify_registration,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/student/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
def student_register():
    """Reject the legacy unverified registration flow."""
    raise HTTPException(
        status_code=status.HTTP_410_GONE,
        detail="Student registration now requires Firebase email verification.",
    )


@router.post("/student/register/firebase", response_model=StudentRegistrationResponse, status_code=status.HTTP_201_CREATED)
def student_register_with_firebase(
    payload: FirebaseStudentRegisterRequest,
    db: Session = Depends(get_db),
):
    """Create a pending student profile for an identity authenticated by Firebase."""
    claims = verify_firebase_id_token(payload.id_token)
    return register_firebase_student(db, payload, claims)


@router.post("/student/register/request-otp", response_model=StudentOtpPendingResponse)
async def student_registration_request_otp(
    payload: StudentRegisterRequest,
    db: Session = Depends(get_db),
):
    """Create a pending student registration and email a one-time verification code."""
    return await request_student_registration_otp_async(db, payload)


@router.post("/student/register/resend-otp", response_model=StudentOtpPendingResponse)
async def student_registration_resend_otp(
    payload: StudentOtpResendRequest,
    db: Session = Depends(get_db),
):
    """Send a replacement code to a pending student within resend limits."""
    return await resend_student_registration_otp_async(db, payload.email)


@router.post("/student/register/verify-otp", response_model=AuthTokenResponse)
def student_registration_verify_otp(
    payload: StudentOtpVerifyRequest,
    db: Session = Depends(get_db),
):
    """Verify a student registration code and only then activate its Firebase identity."""
    return verify_student_registration_otp(
        db,
        email=payload.email,
        code=payload.code,
        password=payload.password,
    )


@router.post("/forgot-password/request-otp", response_model=StudentOtpPendingResponse, status_code=status.HTTP_200_OK)
async def forgot_password_request_otp(payload: ForgotPasswordOtpRequest, db: Session = Depends(get_db)):
    """Send a 6-digit password reset OTP (5-min expiry) to an active user's email."""
    return await request_password_reset_otp_async(db, email=payload.email)


@router.post("/forgot-password/reset", status_code=status.HTTP_200_OK)
def forgot_password_reset(payload: ForgotPasswordResetRequest, db: Session = Depends(get_db)):
    """Verify password reset OTP, set a new password, and revoke all existing sessions."""
    return reset_password_with_otp(
        db,
        email=payload.email,
        code=payload.code,
        new_password=payload.new_password,
    )


@router.post("/change-password", response_model=AuthTokenResponse, status_code=status.HTTP_200_OK)
def change_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Change password for the authenticated account and revoke older sessions."""
    return change_user_password(
        db,
        user=current_user,
        current_password=payload.current_password,
        new_password=payload.new_password,
    )


@router.post("/logout-all", status_code=status.HTTP_200_OK)
def logout_all_devices(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revoke all active JWT tokens and device push tokens across all devices."""
    return logout_user_all_devices(db, user=current_user)


@router.post("/account/delete", status_code=status.HTTP_200_OK)
def delete_account(
    payload: AccountDeleteRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Permanently delete the authenticated user account after password + DELETE confirmation."""
    return delete_user_account_permanently(db, user=current_user, password=payload.password)


@router.post("/student/login", response_model=AuthTokenResponse)
def student_login(payload: LoginRequest, db: Session = Depends(get_db)):
    """Log in as a student user."""
    return authenticate_user(db, payload, expected_role=UserRole.STUDENT)


@router.post("/parent/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
def parent_register(payload: ParentRegisterRequest, db: Session = Depends(get_db)):
    """Register a new parent user."""
    return register_parent(db, payload)


@router.post("/parent/login", response_model=AuthTokenResponse)
def parent_login(payload: LoginRequest, db: Session = Depends(get_db)):
    """Log in as a parent user."""
    return authenticate_user(db, payload, expected_role=UserRole.PARENT)


@router.get("/me", response_model=UserOut)
def get_me(current_user: User = Depends(get_current_user)):
    """Return the currently authenticated user's basic info."""
    return UserOut.model_validate(current_user)


@router.get("/firebase/status")
def firebase_status():
    """Return backend Firebase configuration status without exposing credentials."""
    return {
        "firebase_admin_configured": is_firebase_configured(),
        "fcm_supported": True,
        "firestore_realtime_sync": True,
    }


@router.post("/firebase/verify", response_model=FirebaseVerifyResponse)
def verify_firebase_token(
    payload: FirebaseVerifyRequest,
    db: Session = Depends(get_db),
):
    """Validate a Firebase ID token and optionally issue a session token for an existing matching account."""
    claims = verify_firebase_id_token(payload.id_token)
    uid = str(claims.get("uid") or claims.get("sub") or "")
    email = claims.get("email")
    email_verified = bool(claims.get("email_verified", False))
    if not email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Please verify your email using the Firebase link before logging in.",
        )

    linked_user = None
    jwt_token = None
    if email:
        user = db.scalar(select(User).where(User.email == str(email).lower()))
        if user is not None and user.role == UserRole.STUDENT and not user.email_verified:
            if user.email_otp_hash is not None or user.email_otp_last_sent_at is not None:
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail="Please verify your student registration using the email code.",
                )
            user.email_verified = True
            user.is_active = True
            user.email_otp_hash = None
            user.email_otp_expires_at = None
            user.email_otp_attempts = 0
            user.email_otp_last_sent_at = None
            db.commit()
            db.refresh(user)
        if user is not None and user.is_active and user.email_verified:
            linked_user = UserOut.model_validate(user)
            jwt_token = create_access_token(user.id, user.role.value, token_version=user.token_version)

    return FirebaseVerifyResponse(
        verified=True,
        firebase_uid=uid,
        email=str(email) if email else None,
        linked_user=linked_user,
        access_token=jwt_token,
    )


@router.post("/device-token", status_code=status.HTTP_200_OK)
def register_device_token(
    payload: DeviceTokenRegisterRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Register or update an FCM device token (Android/Web) strictly for the authenticated user."""
    existing = db.scalar(select(DeviceToken).where(DeviceToken.fcm_token == payload.fcm_token))
    if existing is not None:
        existing.user_id = current_user.id
        existing.platform = payload.platform.strip().lower()[:30]
    else:
        db.add(
            DeviceToken(
                user_id=current_user.id,
                fcm_token=payload.fcm_token,
                platform=payload.platform.strip().lower()[:30],
            )
        )
    db.commit()
    return {"status": "registered", "platform": payload.platform.strip().lower()[:30]}


@router.delete("/device-token", status_code=status.HTTP_200_OK)
def unregister_device_token(
    fcm_token: str | None = Query(default=None, max_length=512),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Delete one or all FCM device tokens for the current user upon logout."""
    stmt = select(DeviceToken).where(DeviceToken.user_id == current_user.id)
    if fcm_token:
        stmt = stmt.where(DeviceToken.fcm_token == fcm_token)
    tokens = list(db.scalars(stmt).all())
    for tok in tokens:
        db.delete(tok)
    db.commit()
    return {"status": "removed", "removed_count": len(tokens)}


@router.get("/notification-preferences", response_model=NotificationPreferencesOut)
def get_notification_preferences(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    pref = get_or_create_notification_preferences(db, current_user.id)
    return NotificationPreferencesOut.model_validate(pref)


@router.put("/notification-preferences", response_model=NotificationPreferencesOut)
def update_notification_preferences(
    payload: NotificationPreferencesUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    pref = get_or_create_notification_preferences(db, current_user.id)
    for field in (
        "push_enabled",
        "study_reminders_enabled",
        "exam_reminders_enabled",
        "mock_reminders_enabled",
        "parent_report_alerts_enabled",
        "attention_alerts_enabled",
        "firestore_sync_consent",
        "goal_reminders_enabled",
        "missed_session_reminders_enabled",
        "quiet_hours_enabled",
        "quiet_hours_start",
        "quiet_hours_end",
    ):
        val = getattr(payload, field)
        if val is not None:
            setattr(pref, field, val)
    db.commit()
    db.refresh(pref)
    return NotificationPreferencesOut.model_validate(pref)


@router.post("/device-status", status_code=status.HTTP_200_OK)
def update_realtime_device_status(
    payload: DeviceStatusUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update live device online state in Firestore when consented by the user."""
    synced, status_str = sync_device_realtime_status(
        db,
        user_id=current_user.id,
        platform=payload.platform,
        online=payload.online,
    )
    return {"synced": synced, "status": status_str}


@router.patch("/theme-preference", response_model=UserOut)
def update_theme_preference(
    payload: ThemePreferenceUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Persist the user's light/dark/system theme preference across devices."""
    current_user.theme_preference = payload.theme_preference
    db.commit()
    db.refresh(current_user)
    return UserOut.model_validate(current_user)


@router.get("/webauthn/credentials", response_model=list[PasskeyCredentialOut])
def get_registered_passkeys(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """List browser passkeys registered to the authenticated user."""
    return list_passkeys(db, current_user.id)


@router.delete("/webauthn/credentials/{credential_record_id}", status_code=status.HTTP_200_OK)
def remove_registered_passkey(
    credential_record_id: UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Remove a registered passkey credential from the authenticated user's account."""
    return delete_passkey(db, current_user.id, credential_record_id)


@router.post("/webauthn/register/options")
def webauthn_register_options(
    request: Request,
    payload: WebAuthnOptionsRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Issue a WebAuthn PublicKeyCredentialCreationOptions challenge for an authenticated user."""
    return create_registration_options(
        db,
        user=current_user,
        origin_header=request.headers.get("origin"),
        requested_rp_id=payload.rp_id if payload else None,
    )


@router.post("/webauthn/register/verify", response_model=PasskeyCredentialOut, status_code=status.HTTP_201_CREATED)
def webauthn_register_verify(
    payload: WebAuthnRegisterVerifyRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Verify WebAuthn registration attestation and save the user's passkey public key."""
    return verify_registration(
        db,
        user=current_user,
        raw_id=payload.raw_id,
        client_data_json=payload.client_data_json,
        attestation_object=payload.attestation_object,
        device_name=payload.device_name,
        transports=payload.transports,
    )


@router.post("/webauthn/login/options")
def webauthn_login_options(
    request: Request,
    payload: WebAuthnLoginOptionsRequest | None = None,
    db: Session = Depends(get_db),
):
    """Issue a WebAuthn PublicKeyCredentialRequestOptions challenge for passkey sign-in."""
    return create_login_options(
        db,
        email=payload.email if payload else None,
        expected_role=payload.role if payload else None,
        origin_header=request.headers.get("origin"),
        requested_rp_id=payload.rp_id if payload else None,
    )


@router.post("/webauthn/login/verify", response_model=AuthTokenResponse)
def webauthn_login_verify(
    payload: WebAuthnLoginVerifyRequest,
    db: Session = Depends(get_db),
):
    """Verify WebAuthn assertion signature and issue a normal EyeLock JWT session."""
    return verify_login(
        db,
        raw_id=payload.raw_id,
        client_data_json=payload.client_data_json,
        authenticator_data=payload.authenticator_data,
        signature=payload.signature,
        expected_role=payload.role,
    )
