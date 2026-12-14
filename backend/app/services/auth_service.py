from datetime import datetime, timedelta, timezone
import hmac

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import create_access_token, hash_password, verify_password
from app.models.notification import EmailDeliveryLog, EmailDeliveryStatus, EmailReportType
from app.models.user import DeviceToken, ParentStudentLink, StudentProfile, User, UserRole
from app.schemas.auth import (
    AuthTokenResponse,
    FirebaseStudentRegisterRequest,
    LoginRequest,
    ParentRegisterRequest,
    StudentOtpPendingResponse,
    StudentRegistrationResponse,
    StudentRegisterRequest,
    UserOut,
)
from app.services.email_service import (
    PARENT_EMAIL_OTP_MAX_ATTEMPTS,
    PARENT_EMAIL_OTP_RESEND_COOLDOWN_SECONDS,
    PARENT_EMAIL_OTP_TTL_SECONDS,
    STUDENT_OTP_MAX_ATTEMPTS,
    STUDENT_OTP_MAX_RESENDS,
    STUDENT_OTP_RESEND_COOLDOWN_SECONDS,
    STUDENT_OTP_RESEND_WINDOW_SECONDS,
    STUDENT_OTP_TTL_SECONDS,
    hash_student_registration_otp,
    hash_user_security_otp,
    mask_email_address,
    send_password_reset_otp_async,
    send_parent_account_email_verification_otp_async,
    send_student_registration_otp_async,
)
from app.services.fcm_service import create_or_activate_firebase_student


def register_student(db: Session, payload: StudentRegisterRequest) -> AuthTokenResponse:
    """Register a new student account and create their academic profile."""
    existing = db.scalar(select(User).where(User.email == payload.email.lower()))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user = User(
        email=payload.email.lower(),
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        role=UserRole.STUDENT,
    )
    db.add(user)
    db.flush()

    profile = StudentProfile(
        user_id=user.id,
        education_level=payload.education_level.strip(),
        curriculum=payload.curriculum.strip(),
        course=payload.course.strip(),
    )
    db.add(profile)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        ) from exc
    db.refresh(user)

    token = create_access_token(user.id, user.role.value, token_version=user.token_version)
    return AuthTokenResponse(access_token=token, user=UserOut.model_validate(user))


def register_firebase_student(
    db: Session,
    payload: FirebaseStudentRegisterRequest,
    claims: dict[str, object],
) -> StudentRegistrationResponse:
    """Create or refresh a student profile linked to a Firebase email identity."""
    firebase_email = str(claims.get("email") or "").strip().lower()
    if not firebase_email or firebase_email != str(payload.email).strip().lower():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Firebase account email does not match the registration email.",
        )
    if not claims.get("uid") and not claims.get("sub"):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Firebase identity token has no user identifier.",
        )

    existing = db.scalar(select(User).where(User.email == firebase_email))
    if existing is not None and (
        existing.email_otp_hash is not None or existing.email_otp_last_sent_at is not None
    ):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This account is pending email-code verification.",
        )
    if existing is not None and existing.role != UserRole.STUDENT:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )
    if existing is not None and existing.email_verified and not existing.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account is deactivated.",
        )
    if existing is not None and existing.is_active and existing.email_verified:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists. Please sign in.",
        )

    verified = bool(claims.get("email_verified", False))
    user = existing or User(email=firebase_email, role=UserRole.STUDENT)
    user.email = firebase_email
    user.password_hash = hash_password(payload.password)
    user.full_name = payload.full_name.strip()
    user.is_active = verified
    user.email_verified = verified
    user.email_otp_hash = None
    user.email_otp_expires_at = None
    user.email_otp_attempts = 0
    user.email_otp_last_sent_at = None
    db.add(user)
    db.flush()

    profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == user.id))
    if profile is None:
        profile = StudentProfile(user_id=user.id)
        db.add(profile)
    profile.education_level = payload.education_level.strip()
    profile.curriculum = payload.curriculum.strip()
    profile.course = payload.course.strip()

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from exc

    message = (
        "Email already verified. Please sign in."
        if verified
        else "Student profile created. Complete Firebase email verification to sign in."
    )
    return StudentRegistrationResponse(pending_verification=not verified, message=message)


def register_parent(db: Session, payload: ParentRegisterRequest) -> AuthTokenResponse:
    """Register a new parent account and optionally link to a student via link code."""
    existing = db.scalar(select(User).where(User.email == payload.email.lower()))
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    student_profile: StudentProfile | None = None
    if payload.student_link_code:
        code = payload.student_link_code.strip().upper()
        student_profile = db.scalar(select(StudentProfile).where(StudentProfile.link_code == code))
        if student_profile is None:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Invalid student link code",
            )

    user = User(
        email=payload.email.lower(),
        password_hash=hash_password(payload.password),
        full_name=payload.full_name.strip(),
        role=UserRole.PARENT,
    )
    db.add(user)
    db.flush()

    if student_profile is not None:
        link = ParentStudentLink(
            parent_id=user.id,
            student_id=student_profile.user_id,
            relationship_label=payload.relationship_label.strip() or "Parent",
        )
        db.add(link)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        ) from exc
    db.refresh(user)

    token = create_access_token(user.id, user.role.value, token_version=user.token_version)
    return AuthTokenResponse(access_token=token, user=UserOut.model_validate(user))


def authenticate_user(db: Session, payload: LoginRequest, expected_role: UserRole) -> AuthTokenResponse:
    """Authenticate a student or parent and enforce separate role login."""
    user = db.scalar(select(User).where(User.email == payload.email.lower()))
    if user is None or not verify_password(payload.password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    if user.role != expected_role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"This login endpoint is for {expected_role.value}s only",
        )
    if user.role == UserRole.STUDENT and not user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Email verification pending. Enter the six-digit code sent to your email before logging in."
                if user.email_otp_last_sent_at is not None
                else "Email verification pending. Please verify your email before logging in."
            ),
        )
    if not user.is_active:
        if (
            user.role == UserRole.STUDENT
            and not user.email_verified
        ):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Email verification pending. Please verify your email before logging in.",
            )
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Account is deactivated",
        )

    token = create_access_token(user.id, user.role.value, token_version=user.token_version)
    return AuthTokenResponse(access_token=token, user=UserOut.model_validate(user))


def link_parent_to_student(
    db: Session,
    parent: User,
    student_link_code: str,
    relationship_label: str = "Parent",
    receive_email_reports: bool = True,
) -> ParentStudentLink:
    """Link an authenticated parent to a student using the student's unique link code."""
    code = student_link_code.strip().upper()
    profile = db.scalar(select(StudentProfile).where(StudentProfile.link_code == code))
    if profile is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Student link code not found",
        )

    existing = db.scalar(
        select(ParentStudentLink).where(
            ParentStudentLink.parent_id == parent.id,
            ParentStudentLink.student_id == profile.user_id,
        )
    )
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This student is already linked to your parent account",
        )

    link = ParentStudentLink(
        parent_id=parent.id,
        student_id=profile.user_id,
        relationship_label=relationship_label.strip() or "Parent",
        receive_email_reports=receive_email_reports,
    )
    db.add(link)
    db.commit()
    db.refresh(link)
    return link


def _remaining_cooldown_seconds(
    last_sent_at: datetime | None,
    now: datetime,
    cooldown_seconds: int = STUDENT_OTP_RESEND_COOLDOWN_SECONDS,
) -> int:
    if last_sent_at is None:
        return 0
    sent = last_sent_at if last_sent_at.tzinfo is not None else last_sent_at.replace(tzinfo=timezone.utc)
    elapsed = (now - sent).total_seconds()
    if elapsed < cooldown_seconds:
        return max(1, int(cooldown_seconds - elapsed + 0.999))
    return 0


async def request_parent_account_email_otp_async(
    db: Session,
    *,
    parent: User,
) -> StudentOtpPendingResponse:
    locked_parent = db.scalar(
        select(User)
        .where(User.id == parent.id, User.role == UserRole.PARENT)
        .with_for_update()
    )
    if locked_parent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent account not found.")
    if locked_parent.email_verified:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This parent email is already verified.",
        )

    now = datetime.now(timezone.utc)
    wait_seconds = _remaining_cooldown_seconds(
        locked_parent.email_otp_last_sent_at,
        now,
        PARENT_EMAIL_OTP_RESEND_COOLDOWN_SECONDS,
    )
    if wait_seconds > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Please wait {wait_seconds} seconds before requesting another verification code.",
        )

    log = await send_parent_account_email_verification_otp_async(
        db,
        parent=locked_parent,
    )
    if log.status != EmailDeliveryStatus.SENT:
        locked_parent.email_otp_hash = None
        locked_parent.email_otp_expires_at = None
        locked_parent.email_otp_attempts = 0
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=log.last_error or "Could not send parent verification email right now.",
        )

    masked = mask_email_address(locked_parent.email) or locked_parent.email
    return StudentOtpPendingResponse(
        pending_verification=True,
        masked_email=masked,
        expires_in_seconds=PARENT_EMAIL_OTP_TTL_SECONDS,
        cooldown_seconds=PARENT_EMAIL_OTP_RESEND_COOLDOWN_SECONDS,
        message=f"A 6-digit verification code was sent to {masked}. It expires in 5 minutes.",
    )


def verify_parent_account_email_otp(
    db: Session,
    *,
    parent: User,
    code: str,
) -> User:
    locked_parent = db.scalar(
        select(User)
        .where(User.id == parent.id, User.role == UserRole.PARENT)
        .with_for_update()
    )
    if locked_parent is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Parent account not found.")
    if locked_parent.email_verified:
        return locked_parent
    if locked_parent.email_otp_attempts >= PARENT_EMAIL_OTP_MAX_ATTEMPTS:
        locked_parent.email_otp_hash = None
        locked_parent.email_otp_expires_at = None
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Maximum incorrect verification attempts reached. Request a new code.",
        )
    if not locked_parent.email_otp_hash or not locked_parent.email_otp_expires_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active verification code found. Request a new code.",
        )

    now = datetime.now(timezone.utc)
    expires = locked_parent.email_otp_expires_at
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    if now >= expires:
        locked_parent.email_otp_hash = None
        locked_parent.email_otp_expires_at = None
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification code has expired. Request a new code.",
        )

    expected_hash = hash_user_security_otp(
        purpose="parent-email-verification",
        user_id=locked_parent.id,
        email=locked_parent.email,
        code=code,
    )
    if not hmac.compare_digest(expected_hash, locked_parent.email_otp_hash):
        locked_parent.email_otp_attempts += 1
        remaining = PARENT_EMAIL_OTP_MAX_ATTEMPTS - locked_parent.email_otp_attempts
        if remaining <= 0:
            locked_parent.email_otp_hash = None
            locked_parent.email_otp_expires_at = None
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Maximum incorrect verification attempts reached. Request a new code.",
            )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid verification code. {remaining} attempt(s) remaining.",
        )

    locked_parent.email_verified = True
    locked_parent.email_otp_hash = None
    locked_parent.email_otp_expires_at = None
    locked_parent.email_otp_attempts = 0
    locked_parent.email_otp_last_sent_at = None
    db.commit()
    db.refresh(locked_parent)
    return locked_parent


def _enforce_student_otp_resend_limit(db: Session, user: User, now: datetime) -> None:
    window_start = now - timedelta(seconds=STUDENT_OTP_RESEND_WINDOW_SECONDS)
    resend_count = db.scalar(
        select(func.count(EmailDeliveryLog.id)).where(
            EmailDeliveryLog.student_id == user.id,
            EmailDeliveryLog.report_type == EmailReportType.STUDENT_VERIFICATION,
            EmailDeliveryLog.source_type == "student_registration_resend",
            EmailDeliveryLog.created_at >= window_start,
        )
    ) or 0
    if resend_count >= STUDENT_OTP_MAX_RESENDS:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Maximum verification-code resends reached. Please try again later.",
        )


async def request_student_registration_otp_async(
    db: Session,
    payload: StudentRegisterRequest,
) -> StudentOtpPendingResponse:
    """Create or refresh an unverified student account and email a 6-digit OTP (5-min expiry)."""
    normalized_email = payload.email.lower()
    existing = db.scalar(
        select(User).where(User.email == normalized_email).with_for_update()
    )
    now = datetime.now(timezone.utc)

    if existing is not None:
        if existing.role != UserRole.STUDENT or existing.is_active or existing.email_verified:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists",
            )
        wait_sec = _remaining_cooldown_seconds(existing.email_otp_last_sent_at, now)
        if wait_sec > 0:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Please wait {wait_sec} seconds before requesting a new verification code.",
            )
        _enforce_student_otp_resend_limit(db, existing, now)
        existing.password_hash = hash_password(payload.password)
        existing.full_name = payload.full_name.strip()
        profile = db.scalar(select(StudentProfile).where(StudentProfile.user_id == existing.id))
        if profile is not None:
            profile.education_level = payload.education_level.strip()
            profile.curriculum = payload.curriculum.strip()
            profile.course = payload.course.strip()
        db.commit()
        user = existing
    else:
        user = User(
            email=normalized_email,
            password_hash=hash_password(payload.password),
            full_name=payload.full_name.strip(),
            role=UserRole.STUDENT,
            is_active=False,
            email_verified=False,
        )
        db.add(user)
        db.flush()
        db.add(
            StudentProfile(
                user_id=user.id,
                education_level=payload.education_level.strip(),
                curriculum=payload.curriculum.strip(),
                course=payload.course.strip(),
            )
        )
        try:
            db.commit()
        except IntegrityError as exc:
            db.rollback()
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="An account with this email already exists",
            ) from exc
        db.refresh(user)

    log = await send_student_registration_otp_async(
        db,
        student=user,
        is_resend=existing is not None,
    )
    if log.status != EmailDeliveryStatus.SENT:
        user.email_otp_hash = None
        user.email_otp_expires_at = None
        user.email_otp_attempts = 0
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=log.last_error or "Could not send verification email right now. Please try again.",
        )

    masked = mask_email_address(normalized_email) or normalized_email
    return StudentOtpPendingResponse(
        pending_verification=True,
        masked_email=masked,
        expires_in_seconds=STUDENT_OTP_TTL_SECONDS,
        cooldown_seconds=STUDENT_OTP_RESEND_COOLDOWN_SECONDS,
        message=f"A 6-digit verification code has been sent to {masked}. It expires in 5 minutes.",
    )


async def resend_student_registration_otp_async(
    db: Session,
    email: str,
) -> StudentOtpPendingResponse:
    """Resend a fresh 6-digit OTP to a pending student account with cooldown enforcement."""
    normalized_email = email.strip().lower()
    user = db.scalar(
        select(User)
        .where(User.email == normalized_email, User.role == UserRole.STUDENT)
        .with_for_update()
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No pending student registration found for this email.",
        )
    if user.is_active or user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This student account is already verified. Please log in.",
        )

    now = datetime.now(timezone.utc)
    wait_sec = _remaining_cooldown_seconds(user.email_otp_last_sent_at, now)
    if wait_sec > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Please wait {wait_sec} seconds before requesting another verification code.",
        )
    _enforce_student_otp_resend_limit(db, user, now)

    log = await send_student_registration_otp_async(db, student=user, is_resend=True)
    if log.status != EmailDeliveryStatus.SENT:
        user.email_otp_hash = None
        user.email_otp_expires_at = None
        user.email_otp_attempts = 0
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=log.last_error or "Could not send verification email right now. Please try again.",
        )

    masked = mask_email_address(normalized_email) or normalized_email
    return StudentOtpPendingResponse(
        pending_verification=True,
        masked_email=masked,
        expires_in_seconds=STUDENT_OTP_TTL_SECONDS,
        cooldown_seconds=STUDENT_OTP_RESEND_COOLDOWN_SECONDS,
        message=f"A new 6-digit verification code has been sent to {masked}.",
    )


def verify_student_registration_otp(
    db: Session,
    *,
    email: str,
    code: str,
    password: str,
) -> AuthTokenResponse:
    """Verify student registration OTP (5-min expiry, max attempts, single-use) and activate account."""
    normalized_email = email.strip().lower()
    user = db.scalar(
        select(User)
        .where(User.email == normalized_email, User.role == UserRole.STUDENT)
        .with_for_update()
    )
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No pending student registration found for this email.",
        )
    if user.is_active or user.email_verified:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This student account is already verified. Please log in.",
        )
    if not user.email_otp_hash or not user.email_otp_expires_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active verification code found. Please request a new OTP.",
        )
    if user.email_otp_attempts >= STUDENT_OTP_MAX_ATTEMPTS:
        user.email_otp_hash = None
        user.email_otp_expires_at = None
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Maximum incorrect OTP attempts reached. Please request a new verification code.",
        )

    now = datetime.now(timezone.utc)
    expires = (
        user.email_otp_expires_at
        if user.email_otp_expires_at.tzinfo is not None
        else user.email_otp_expires_at.replace(tzinfo=timezone.utc)
    )
    if now >= expires:
        user.email_otp_hash = None
        user.email_otp_expires_at = None
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Verification code has expired. Please request a new OTP.",
        )

    expected_hash = hash_student_registration_otp(
        student_id=user.id,
        email=normalized_email,
        code=code,
    )
    if not hmac.compare_digest(expected_hash, user.email_otp_hash) or not verify_password(
        password, user.password_hash
    ):
        user.email_otp_attempts += 1
        remaining = STUDENT_OTP_MAX_ATTEMPTS - user.email_otp_attempts
        if remaining <= 0:
            user.email_otp_hash = None
            user.email_otp_expires_at = None
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many incorrect attempts. Please request a new verification code.",
            )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid verification code. {remaining} attempt(s) remaining.",
        )

    create_or_activate_firebase_student(
        student_id=user.id,
        email=normalized_email,
        password=password,
    )
    user.is_active = True
    user.email_verified = True
    user.email_otp_hash = None
    user.email_otp_expires_at = None
    user.email_otp_attempts = 0
    user.email_otp_last_sent_at = None
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id, user.role.value, token_version=user.token_version)
    return AuthTokenResponse(access_token=token, user=UserOut.model_validate(user))


async def request_password_reset_otp_async(
    db: Session,
    *,
    email: str,
) -> StudentOtpPendingResponse:
    """Send a 6-digit password reset OTP (5-min expiry, cooldown enforced) for an active account."""
    normalized_email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    masked = mask_email_address(normalized_email) or normalized_email
    if user is None or not user.is_active:
        return StudentOtpPendingResponse(
            pending_verification=True,
            masked_email=masked,
            expires_in_seconds=STUDENT_OTP_TTL_SECONDS,
            cooldown_seconds=STUDENT_OTP_RESEND_COOLDOWN_SECONDS,
            message=f"If an active account exists for {masked}, a 6-digit password reset code has been sent.",
        )

    now = datetime.now(timezone.utc)
    wait_sec = _remaining_cooldown_seconds(user.password_reset_last_sent_at, now)
    if wait_sec > 0:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Please wait {wait_sec} seconds before requesting another password reset code.",
        )

    log = await send_password_reset_otp_async(db, user=user)
    if log.status != EmailDeliveryStatus.SENT:
        user.password_reset_last_sent_at = None
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=log.last_error or "Could not send password reset email right now. Please try again.",
        )

    return StudentOtpPendingResponse(
        pending_verification=True,
        masked_email=masked,
        expires_in_seconds=STUDENT_OTP_TTL_SECONDS,
        cooldown_seconds=STUDENT_OTP_RESEND_COOLDOWN_SECONDS,
        message=f"A 6-digit password reset code has been sent to {masked}. It expires in 5 minutes.",
    )


def reset_password_with_otp(
    db: Session,
    *,
    email: str,
    code: str,
    new_password: str,
) -> dict[str, str]:
    """Verify password reset OTP, update password hash, clear OTP, and revoke all existing sessions."""
    normalized_email = email.strip().lower()
    user = db.scalar(select(User).where(User.email == normalized_email))
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password reset code.",
        )
    if not user.password_reset_otp_hash or not user.password_reset_otp_expires_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active password reset code found. Please request a new code.",
        )
    if user.password_reset_otp_attempts >= STUDENT_OTP_MAX_ATTEMPTS:
        user.password_reset_otp_hash = None
        user.password_reset_otp_expires_at = None
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Maximum incorrect attempts reached. Please request a new password reset code.",
        )

    now = datetime.now(timezone.utc)
    expires = (
        user.password_reset_otp_expires_at
        if user.password_reset_otp_expires_at.tzinfo is not None
        else user.password_reset_otp_expires_at.replace(tzinfo=timezone.utc)
    )
    if now > expires:
        user.password_reset_otp_hash = None
        user.password_reset_otp_expires_at = None
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Password reset code has expired. Please request a new code.",
        )

    expected_hash = hash_user_security_otp(
        purpose="password-reset",
        user_id=user.id,
        email=normalized_email,
        code=code,
    )
    if not hmac.compare_digest(expected_hash, user.password_reset_otp_hash):
        user.password_reset_otp_attempts += 1
        remaining = STUDENT_OTP_MAX_ATTEMPTS - user.password_reset_otp_attempts
        if remaining <= 0:
            user.password_reset_otp_hash = None
            user.password_reset_otp_expires_at = None
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail="Too many incorrect attempts. Please request a new password reset code.",
            )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid password reset code. {remaining} attempt(s) remaining.",
        )

    user.password_hash = hash_password(new_password)
    user.password_reset_otp_hash = None
    user.password_reset_otp_expires_at = None
    user.password_reset_otp_attempts = 0
    user.token_version = int(getattr(user, "token_version", 1) or 1) + 1

    for tok in db.scalars(select(DeviceToken).where(DeviceToken.user_id == user.id)).all():
        db.delete(tok)

    db.commit()
    return {"status": "password_reset", "message": "Password updated. All previous sessions were signed out."}


def change_user_password(
    db: Session,
    *,
    user: User,
    current_password: str,
    new_password: str,
) -> AuthTokenResponse:
    """Verify current password, update hash, revoke older sessions, and issue a fresh token."""
    if not verify_password(current_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Current password is incorrect",
        )
    if verify_password(new_password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different from your current password",
        )

    user.password_hash = hash_password(new_password)
    user.token_version = int(getattr(user, "token_version", 1) or 1) + 1
    db.commit()
    db.refresh(user)

    token = create_access_token(user.id, user.role.value, token_version=user.token_version)
    return AuthTokenResponse(access_token=token, user=UserOut.model_validate(user))


def logout_user_all_devices(db: Session, *, user: User) -> dict[str, int | str]:
    """Revoke all JWT sessions and remove registered device push tokens for the user."""
    user.token_version = int(getattr(user, "token_version", 1) or 1) + 1
    tokens = list(db.scalars(select(DeviceToken).where(DeviceToken.user_id == user.id)).all())
    for tok in tokens:
        db.delete(tok)
    db.commit()
    return {
        "status": "logged_out_all_devices",
        "removed_device_tokens": len(tokens),
        "token_version": user.token_version,
    }


def delete_user_account_permanently(
    db: Session,
    *,
    user: User,
    password: str,
) -> dict[str, str]:
    """Verify password and permanently delete the authenticated account and associated records."""
    if not verify_password(password, user.password_hash):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Password verification failed",
        )
    user.token_version = int(getattr(user, "token_version", 1) or 1) + 1
    db.delete(user)
    db.commit()
    return {"status": "account_deleted"}
