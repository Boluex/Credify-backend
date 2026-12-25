from fastapi import APIRouter

from app.api.health import router as health_router
from app.modules.accounts.router import router as accounts_router
from app.modules.beneficiaries.router import router as beneficiaries_router
from app.modules.bills.router import router as bills_router
from app.modules.celebrations.router import router as celebrations_router
from app.modules.events.router import router as events_router
from app.modules.identity.operations_router import router as operations_router
from app.modules.identity.router import router as identity_router
from app.modules.kyc.router import router as kyc_router
from app.modules.liveness.router import router as liveness_router
from app.modules.shield.router import router as shield_router
from app.modules.tiers.router import router as tiers_router
from app.modules.transfers.router import router as transfers_router

router = APIRouter(prefix="/api/v1")
router.include_router(health_router)
router.include_router(identity_router)
router.include_router(celebrations_router)
router.include_router(shield_router)
router.include_router(operations_router)
router.include_router(accounts_router)
router.include_router(beneficiaries_router)
router.include_router(transfers_router)
router.include_router(bills_router)
router.include_router(events_router)
router.include_router(kyc_router)
router.include_router(liveness_router)
router.include_router(tiers_router)
