import json
from datetime import date
from typing import Literal
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError

from app.core.errors import ApplicationError
from app.modules.kyc.schemas import KycKind, SubmissionRequest


class PrivateIdentity(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: Literal[1]
    submission_id: UUID
    user_id: UUID
    kind: KycKind
    identifier: SecretStr
    legal_name: SecretStr
    date_of_birth: date = Field(repr=False)


class KycCipher:
    def __init__(self, keys: list[SecretStr]):
        if not keys:
            raise ValueError("KYC encryption keys are required")
        self.primary = Fernet(keys[0].get_secret_value().encode("ascii"))
        self.keys = MultiFernet([Fernet(key.get_secret_value().encode("ascii")) for key in keys])

    def encrypt(self, submission_id: UUID, user_id: UUID, data: SubmissionRequest) -> bytes:
        payload = {
            "version": 1,
            "submission_id": str(submission_id),
            "user_id": str(user_id),
            "kind": data.kind,
            "identifier": data.identifier.get_secret_value(),
            "legal_name": data.legal_name.get_secret_value(),
            "date_of_birth": data.date_of_birth.isoformat(),
        }
        return self.keys.encrypt(json.dumps(payload, ensure_ascii=False).encode())

    def decrypt(
        self, submission_id: UUID, user_id: UUID, kind: str, ciphertext: bytes
    ) -> PrivateIdentity:
        try:
            identity = PrivateIdentity.model_validate_json(self.keys.decrypt(ciphertext))
            if (identity.submission_id, identity.user_id, identity.kind) != (
                submission_id,
                user_id,
                kind,
            ):
                raise ValueError("Encrypted record context does not match")
            return identity
        except (InvalidToken, ValidationError, ValueError):
            raise ApplicationError(
                "kyc_data_unavailable", "Sensitive data is unavailable.", 503
            ) from None

    def rotate(
        self, submission_id: UUID, user_id: UUID, kind: str, ciphertext: bytes
    ) -> bytes | None:
        self.decrypt(submission_id, user_id, kind, ciphertext)
        try:
            self.primary.decrypt(ciphertext)
            return None
        except InvalidToken:
            return self.keys.rotate(ciphertext)
