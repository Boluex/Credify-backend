import hashlib
import re
import secrets
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ApplicationError
from app.core.tier_policy import business_day, ngn_amount
from app.database.models import OutboxEvent
from app.integrations.fineract.adapter import CoreBankingAdapter
from app.integrations.fineract.errors import CoreBankingError, CoreRejected
from app.modules.accounts.models import CoreAccountMapping, CoreOnboarding
from app.modules.bills.catalog import (
    DATA_PROVIDERS,
    EDUCATION_PROVIDERS,
    ELECTRICITY_PROVIDERS,
    TELECOM_PROVIDERS,
    BillProvider,
    find_product,
)
from app.modules.bills.models import BillPayment
from app.modules.bills.schemas import (
    BillCatalogResponse,
    BillPaymentResponse,
    BillPayRequest,
    BillProductItem,
    BillProviderItem,
    BillVerifyRequest,
    BillVerifyResponse,
)
from app.modules.identity.authorization import lock_authorized_actor
from app.modules.identity.service import AuthenticatedUser

_DEMO_CUSTOMERS = [
    ("ADEWALE OLAYINKA", "14 Allen Avenue, Ikeja, Lagos"),
    ("CHINEDU OKAFOR", "22 Wuse II Crescent, Abuja"),
    ("FATIMA IBRAHIM", "8 Ring Road Estate, Ibadan"),
    ("TEMITOPE BALOGUN", "45 Lekki Phase 1, Lagos"),
    ("EMEKA NWOSU", "19 GRA Phase 2, Port Harcourt"),
    ("AISHA BELLO", "7 Nassarawa GRA, Kano"),
]


def _serialize_providers(items: list[BillProvider]) -> list[BillProviderItem]:
    return [
        BillProviderItem(
            code=p["code"],
            name=p["name"],
            category=p["category"],
            products=[
                BillProductItem(
                    code=prod["code"],
                    name=prod["name"],
                    price=format(prod["price"], ".2f") if prod["price"] is not None else None,
                    subtitle=prod["subtitle"],
                )
                for prod in p["products"]
            ],
        )
        for p in items
    ]


def get_catalog() -> BillCatalogResponse:
    return BillCatalogResponse(
        electricity=_serialize_providers(ELECTRICITY_PROVIDERS),
        education=_serialize_providers(EDUCATION_PROVIDERS),
        airtime=_serialize_providers(TELECOM_PROVIDERS),
        data=_serialize_providers(DATA_PROVIDERS),
    )


def verify_bill_recipient(request: BillVerifyRequest) -> BillVerifyResponse:
    found = find_product(request.category, request.provider_code, request.product_code)
    if found is None:
        raise ApplicationError("bill_product_not_found", "Bill provider or plan not found.", 404)
    provider, product = found
    cleaned = re.sub(r"\s+", "", request.recipient_ref)
    if request.category == "electricity" and not re.fullmatch(r"\d{11,13}", cleaned):
        raise ApplicationError(
            "invalid_meter", "Enter a valid 11 to 13 digit electricity meter number.", 422
        )
    if request.category == "education" and not re.fullmatch(r"[A-Za-z0-9]{10,16}", cleaned):
        raise ApplicationError(
            "invalid_profile_code",
            "Enter a valid 10-digit profile code or phone number.",
            422,
        )
    idx = int(hashlib.sha256(cleaned.encode("ascii")).hexdigest()[:8], 16) % len(_DEMO_CUSTOMERS)
    name, address = _DEMO_CUSTOMERS[idx]
    return BillVerifyResponse(
        valid=True,
        customer_name=name,
        address_or_detail=(
            address if request.category == "electricity" else f"Candidate Ref · {cleaned}"
        ),
        provider_name=provider["name"],
        product_name=product["name"],
        min_amount="1000.00"
        if request.category == "electricity"
        else format(product["price"] or Decimal("1000.00"), ".2f"),
    )


def _generate_credentials(
    category: str, product_code: str, amount: Decimal
) -> tuple[str | None, str | None, str | None]:
    if category == "electricity" and product_code == "prepaid":
        groups = ["".join(str(secrets.randbelow(10)) for _ in range(4)) for _ in range(5)]
        token = "-".join(groups)
        kwh = (amount / Decimal("68.50")).quantize(Decimal("0.1"))
        return token, None, f"{kwh} kWh"
    if category == "education":
        pin = "".join(str(secrets.randbelow(10)) for _ in range(12))
        serial = f"CRD{secrets.token_hex(4).upper()}"
        return pin, serial, None
    return None, None, None


def pay_bill(
    session: Session,
    authenticated: AuthenticatedUser,
    request: BillPayRequest,
    idempotency_key: UUID,
    adapter: CoreBankingAdapter,
    settings: Settings,
) -> BillPaymentResponse:
    if not settings.demo_sandbox_enabled or settings.environment != "development":
        raise ApplicationError("sandbox_disabled", "Bill payments are not enabled.", 503)

    found = find_product(request.category, request.provider_code, request.product_code)
    if found is None:
        raise ApplicationError("bill_product_not_found", "Bill provider or plan not found.", 404)
    provider, product = found
    cleaned_ref = request.recipient_ref.strip()
    if request.category == "electricity" and not re.fullmatch(r"\d{11,13}", cleaned_ref):
        raise ApplicationError(
            "invalid_meter", "Enter a valid 11 to 13 digit electricity meter number.", 422
        )
    if request.category in {"airtime", "data"} and not re.fullmatch(
        r"(?:\+234|0)[789]\d{9}", cleaned_ref
    ):
        raise ApplicationError(
            "invalid_phone", "Enter a valid 11-digit Nigerian phone number.", 422
        )

    if product["price"] is not None:
        amount = (product["price"] * Decimal(request.quantity)).quantize(Decimal("0.01"))
    else:
        if not request.amount:
            raise ApplicationError("invalid_amount", "Enter a valid NGN amount.", 422)
        try:
            amount = ngn_amount(request.amount)
        except (ValueError, ArithmeticError):
            raise ApplicationError(
                "invalid_amount", "Use a positive two-decimal NGN amount.", 422
            ) from None
        if request.category == "electricity" and amount < Decimal("500.00"):
            raise ApplicationError(
                "invalid_amount", "Minimum electricity purchase is NGN 500.00.", 422
            )
        if request.category == "airtime" and amount < Decimal("50.00"):
            raise ApplicationError("invalid_amount", "Minimum airtime recharge is NGN 50.00.", 422)

    key_hash = hashlib.sha256(str(idempotency_key).encode("ascii")).hexdigest()
    with session.begin():
        actor = lock_authorized_actor(session, authenticated)
        existing = session.scalar(
            select(BillPayment).where(
                BillPayment.user_id == actor.id,
                BillPayment.idempotency_key_hash == key_hash,
            )
        )
        if existing is not None:
            return _to_response(existing)

        onboarding = session.get(CoreOnboarding, actor.id)
        mapping = session.scalar(
            select(CoreAccountMapping).where(
                CoreAccountMapping.user_id == actor.id,
                CoreAccountMapping.purpose == "primary_wallet",
            )
        )
        if onboarding is None or onboarding.state != "READY" or mapping is None:
            raise ApplicationError(
                "account_not_ready", "Verify your BVN and activate your wallet first.", 409
            )
        core_account_id = mapping.core_account_id

    today = business_day(datetime.now(UTC))
    try:
        tx_id = adapter.withdraw(
            account_id=core_account_id,
            amount=amount,
            on_date=today,
            operation_key=idempotency_key,
            payment_type_id=settings.fineract_payment_type_id,
        )
    except CoreRejected:
        raise ApplicationError(
            "insufficient_balance",
            "Insufficient wallet balance to complete this payment.",
            409,
        ) from None
    except CoreBankingError:
        raise ApplicationError(
            "bill_payment_unavailable",
            "Could not process this bill payment right now. Try again.",
            503,
        ) from None

    token_or_pin, serial_number, units = _generate_credentials(
        request.category, request.product_code, amount
    )
    reference = f"CRD-BIL-{uuid4().hex[:10].upper()}"
    with session.begin():
        row = BillPayment(
            user_id=authenticated.user.id,
            category=request.category,
            provider_code=provider["code"],
            provider_name=provider["name"],
            product_code=product["code"],
            product_name=product["name"],
            recipient_ref=cleaned_ref,
            recipient_name=request.recipient_name,
            amount=amount,
            currency="NGN",
            status="SUCCEEDED",
            token_or_pin=token_or_pin,
            serial_number=serial_number,
            units=units,
            reference=reference,
            core_transaction_id=tx_id,
            idempotency_key_hash=key_hash,
        )
        session.add(row)
        session.flush()
        session.add(
            OutboxEvent(
                event_type="bill.payment_succeeded",
                aggregate_type="bill",
                aggregate_id=row.id,
                topic="credify.bill.events",
                payload={
                    "bill_id": str(row.id),
                    "category": row.category,
                    "provider_code": row.provider_code,
                    "amount": format(row.amount, ".2f"),
                },
            )
        )
        return _to_response(row)


def list_bill_payments(
    session: Session, owner_id: UUID, *, limit: int = 50
) -> list[BillPaymentResponse]:
    rows = session.scalars(
        select(BillPayment)
        .where(BillPayment.user_id == owner_id)
        .order_by(BillPayment.created_at.desc())
        .limit(limit)
    ).all()
    return [_to_response(row) for row in rows]


def _to_response(row: BillPayment) -> BillPaymentResponse:
    return BillPaymentResponse(
        id=row.id,
        category=row.category,
        provider_code=row.provider_code,
        provider_name=row.provider_name,
        product_code=row.product_code,
        product_name=row.product_name,
        recipient_ref=row.recipient_ref,
        recipient_name=row.recipient_name,
        amount=format(row.amount, ".2f"),
        currency="NGN",
        status=row.status,
        token_or_pin=row.token_or_pin,
        serial_number=row.serial_number,
        units=row.units,
        reference=row.reference,
        created_at=row.created_at,
    )
