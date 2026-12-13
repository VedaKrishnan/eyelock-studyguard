from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, EmailStr, Field, field_validator

from app.models.user import UserRole


class StudentRegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=150)
    education_level: str = Field(default="", max_length=120)
    curriculum: str = Field(default="", max_length=120)
    course: str = Field(default="", max_length=120)

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must contain at least 2 non-space characters")
        return cleaned


class FirebaseStudentRegisterRequest(StudentRegisterRequest):
    id_token: str = Field(min_length=20, max_length=8192)


class ParentRegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    full_name: str = Field(min_length=2, max_length=150)
    student_link_code: str | None = Field(default=None, max_length=16)
    relationship_label: str = Field(default="Parent", max_length=60)

    @field_validator("full_name")
    @classmethod
    def validate_full_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must contain at least 2 non-space characters")
        return cleaned

    @field_validator("student_link_code")
    @classmethod
    def normalize_link_code(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        return cleaned or None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class UserOut(BaseModel):
    id: UUID
    email: EmailStr
    full_name: str
    role: UserRole
    is_active: bool
    theme_preference: str = "light"
    created_at: datetime

    model_config = {"from_attributes": True}


class ThemePreferenceUpdateRequest(BaseModel):
    theme_preference: str = Field(min_length=4, max_length=16)

    @field_validator("theme_preference")
    @classmethod
    def validate_theme(cls, value: str) -> str:
        cleaned = value.strip().lower()
        if cleaned not in {"light", "dark", "system"}:
            raise ValueError("theme_preference must be 'light', 'dark', or 'system'")
        return cleaned


class PasskeyCredentialOut(BaseModel):
    id: UUID
    device_name: str
    cose_alg: int
    sign_count: int
    transports: str
    last_used_at: datetime | None
    created_at: datetime

    model_config = {"from_attributes": True}


class WebAuthnOptionsRequest(BaseModel):
    rp_id: str | None = Field(default=None, max_length=255)


class WebAuthnLoginOptionsRequest(BaseModel):
    email: EmailStr | None = None
    role: UserRole | None = None
    rp_id: str | None = Field(default=None, max_length=255)


class WebAuthnRegisterVerifyRequest(BaseModel):
    raw_id: str = Field(min_length=8, max_length=1024)
    client_data_json: str = Field(min_length=8, max_length=8192)
    attestation_object: str = Field(min_length=8, max_length=32768)
    device_name: str = Field(default="Browser Passkey", max_length=120)
    transports: list[str] = Field(default_factory=list)


class WebAuthnLoginVerifyRequest(BaseModel):
    raw_id: str = Field(min_length=8, max_length=1024)
    client_data_json: str = Field(min_length=8, max_length=8192)
    authenticator_data: str = Field(min_length=8, max_length=8192)
    signature: str = Field(min_length=8, max_length=4096)
    role: UserRole | None = None


class AuthTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


class StudentOtpPendingResponse(BaseModel):
    pending_verification: bool = True
    masked_email: str
    expires_in_seconds: int = 300
    cooldown_seconds: int = 60
    message: str


class StudentRegistrationResponse(BaseModel):
    pending_verification: bool
    message: str


class StudentOtpVerifyRequest(BaseModel):
    email: EmailStr
    code: str = Field(min_length=6, max_length=12)
    password: str = Field(min_length=8, max_length=128)

    @field_validator("code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) != 6 or not cleaned.isdigit():
            raise ValueError("Verification code must be a 6-digit number")
        return cleaned


class StudentOtpResendRequest(BaseModel):
    email: EmailStr


class ForgotPasswordOtpRequest(BaseModel):
    email: EmailStr


class ForgotPasswordResetRequest(BaseModel):
    email: EmailStr
    code: str = Field(min_length=6, max_length=12)
    new_password: str = Field(min_length=8, max_length=128)

    @field_validator("code")
    @classmethod
    def normalize_reset_code(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) != 6 or not cleaned.isdigit():
            raise ValueError("Reset verification code must be a 6-digit number")
        return cleaned


class ChangePasswordRequest(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)


class AccountDeleteRequest(BaseModel):
    password: str = Field(min_length=1, max_length=128)
    confirmation: str = Field(min_length=1, max_length=20)

    @field_validator("confirmation")
    @classmethod
    def validate_confirmation(cls, value: str) -> str:
        if value.strip().upper() != "DELETE":
            raise ValueError("Type DELETE to confirm permanent account deletion")
        return "DELETE"


class DeviceTokenRegisterRequest(BaseModel):
    fcm_token: str = Field(min_length=10, max_length=512)
    platform: str = Field(default="android", max_length=30)


class DeviceStatusUpdateRequest(BaseModel):
    platform: str = Field(default="web", max_length=30)
    online: bool = True


class NotificationPreferencesOut(BaseModel):
    push_enabled: bool
    study_reminders_enabled: bool
    exam_reminders_enabled: bool
    mock_reminders_enabled: bool
    parent_report_alerts_enabled: bool
    attention_alerts_enabled: bool
    firestore_sync_consent: bool
    goal_reminders_enabled: bool = True
    missed_session_reminders_enabled: bool = True
    quiet_hours_enabled: bool = False
    quiet_hours_start: int = 22
    quiet_hours_end: int = 7

    model_config = {"from_attributes": True}


class NotificationPreferencesUpdate(BaseModel):
    push_enabled: bool | None = None
    study_reminders_enabled: bool | None = None
    exam_reminders_enabled: bool | None = None
    mock_reminders_enabled: bool | None = None
    parent_report_alerts_enabled: bool | None = None
    attention_alerts_enabled: bool | None = None
    firestore_sync_consent: bool | None = None
    goal_reminders_enabled: bool | None = None
    missed_session_reminders_enabled: bool | None = None
    quiet_hours_enabled: bool | None = None
    quiet_hours_start: int | None = Field(default=None, ge=0, le=23)
    quiet_hours_end: int | None = Field(default=None, ge=0, le=23)


class FirebaseVerifyRequest(BaseModel):
    id_token: str = Field(min_length=20)


class FirebaseVerifyResponse(BaseModel):
    verified: bool
    firebase_uid: str
    email: str | None = None
    linked_user: UserOut | None = None
    access_token: str | None = None
    token_type: str = "bearer"


class LinkStudentByCodeRequest(BaseModel):
    student_link_code: str = Field(min_length=4, max_length=16)
    relationship_label: str = Field(default="Parent", max_length=60)
    receive_email_reports: bool = True


class LinkedAccountOut(BaseModel):
    link_id: UUID
    user_id: UUID
    full_name: str
    email: EmailStr
    relationship_label: str
    receive_email_reports: bool
    created_at: datetime
