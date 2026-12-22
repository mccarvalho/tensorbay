"""Purchase prices are visible only to Supply Chain, Finance and admins (``supply.cost.read``)."""

from neocloud.auth.dependencies import CurrentUser
from neocloud.auth.rbac import Permission
from neocloud.domains.capacity import schemas


def can_see_costs(user: CurrentUser) -> bool:
    return user.has_permission(Permission.SUPPLY_COST_READ)


def mask_order(out: schemas.SupplyOrderRead, user: CurrentUser) -> schemas.SupplyOrderRead:
    if not can_see_costs(user):
        out.unit_price_per_server = None
        out.total_value = None
        out.payment_terms = None
    if not user.has_permission(Permission.SUPPLIER_READ):  # supplier identity is internal
        out.supplier_id = None
        out.supplier_quote = None
        for lot in out.lots:
            lot.carrier = lot.tracking_ref = None
    return out


def mask_incoming(obj, user: CurrentUser) -> schemas.IncomingCapacityRead:  # noqa: ANN001
    out = schemas.IncomingCapacityRead.model_validate(obj)
    if not can_see_costs(user):
        out.unit_price = None
    return out
