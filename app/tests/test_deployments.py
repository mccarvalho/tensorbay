"""Deployments: the checklist, costs, who sees what, and the link to the sales availability list."""
from datetime import date, timedelta

from httpx import AsyncClient

from neocloud.auth.dependencies import CurrentUser, get_current_user
from neocloud.auth.rbac import ROLE_PERMISSIONS, Role
from neocloud.domains.deployments import service, templates
from neocloud.main import app

V1 = "/v1"
D = f"{V1}/deployments"

POSITIVO = {
    "name": "B300 Air - 64 servers - Brazil #1", "gpu_model": "HGX B300", "cooling": "AIR", "units": 64,
    "country": "Brazil", "site_label": "Brazil (São Paulo)", "owner": "Supply Chain",
    "purchase_total_usd": "51590510.51", "first_installment_pct": "40",
    "parties": [
        {"name": "Supermicro", "role": "MANUFACTURER"},
        {"name": "Positivo", "role": "SELLER_ASSEMBLER", "legal_entity": "TensorBay Tecnologia e Soluções Digitais Ltda."},
        {"name": "Bull", "role": "INSTALLER", "scope": "Installation and go-live (proposal pending)"},
        {"name": "Ascenty", "role": "DATACENTER", "legal_entity": "TensorBay Technology LLC"},
    ],
}


def _as(role: Role):
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        subject=f"{role}-user", email=f"{role.lower()}@tensorbay.io", roles=[role], permissions=set(ROLE_PERMISSIONS[role]))


def _admin():
    app.dependency_overrides.pop(get_current_user, None)


async def _create(client: AsyncClient, **over) -> dict:
    r = await client.post(D, json={**POSITIVO, **over})
    assert r.status_code == 201, r.text
    return r.json()


def _m(dep: dict, code: str) -> dict:
    return next(m for m in dep["milestones"] if m["code"] == code)


async def _set(client, dep, code, **body) -> dict:
    r = await client.patch(f"{D}/{dep['id']}/milestones/{_m(dep, code)['id']}", json=body)
    assert r.status_code == 200, r.text
    return r.json()


async def test_create_builds_the_checklist_power_costs_and_parties(client: AsyncClient):
    dep = await _create(client)
    assert dep["code"] == "DEP-001" and dep["gpus_total"] == 512 and dep["units"] == 64 and dep["quantity_unit"] == "GPUS"
    assert dep["phase"] == "PLANNING" and dep["health"] == "ON_TRACK" and dep["progress_pct"] == 0
    assert float(dep["power_required_kw"]) == 736.0  # 64 servers x 11.5 kW
    assert len(dep["milestones"]) == len(templates.OWN_HARDWARE)
    assert [p["role"] for p in dep["parties"]] == ["MANUFACTURER", "SELLER_ASSEMBLER", "INSTALLER", "DATACENTER"]
    assert _m(dep, "HOMOLOGATION")["is_gate"] and "Positivo 2.2.1.2" in _m(dep, "HOMOLOGATION")["clause"]
    # The contract total is split 40 / 60 and nothing is lost to rounding.
    server = [c for c in dep["costs"] if c["category"] == "SERVER_PURCHASE"]
    assert [c["amount_planned"] for c in server] == ["20636204.20", "30954306.31"]
    assert sum(float(c["amount_planned"]) for c in server) == 51590510.51
    assert [c["milestone_code"] for c in server] == ["P1_PAID", "P2_PAID"]
    usd = next(t for t in dep["cost_totals"] if t["currency"] == "USD")
    assert float(usd["planned"]) == 51590510.51 and float(usd["paid"]) == 0  # the template lines in BRL have no amount yet
    assert (await client.post(D, json={**POSITIVO, "name": "Second"})).json()["code"] == "DEP-002"


async def test_racks_are_counted_in_gpus_and_cloud_has_a_short_checklist(client: AsyncClient):
    gb = await _create(client, gpu_model="GB200", cooling=None, units=5, purchase_total_usd=None)
    assert gb["quantity_unit"] == "RACKS" and gb["gpus_total"] == 360 and gb["cooling"] == "LIQUID"
    assert float(gb["power_required_kw"]) == 600.0
    cloud = await _create(client, type="CLOUD_PROVIDER", gpu_model="B300", units=32, purchase_total_usd=None,
                          parties=[{"name": "Oracle", "role": "CLOUD_PROVIDER"}])
    assert len(cloud["milestones"]) == len(templates.CLOUD_PROVIDER) < 10


async def test_milestones_drive_phase_progress_and_health(client: AsyncClient):
    dep = await _create(client, commercial_release_date="2027-09-15")
    dep = await _set(client, dep, "GTC_SENT", status="IN_PROGRESS")
    assert dep["phase"] == "PROCUREMENT"
    dep = await _set(client, dep, "GTC_SENT", actual_date="2026-12-10")  # a date means done
    assert _m(dep, "GTC_SENT")["status"] == "DONE" and dep["progress_pct"] > 0
    dep = await _set(client, dep, "PROD_START", status="IN_PROGRESS")
    assert dep["phase"] == "MANUFACTURING"
    dep = await _set(client, dep, "RACKING", status="IN_PROGRESS")
    assert dep["phase"] == "INSTALLATION"
    # Blocked is delayed and keeps the reason; unblocking clears it.
    dep = await _set(client, dep, "HOMOLOGATION", status="BLOCKED", blocked_reason="Waiting for BIS")
    assert dep["health"] == "DELAYED" and dep["open_blocked"] == 1
    dep = await _set(client, dep, "HOMOLOGATION", status="IN_PROGRESS")
    assert _m(dep, "HOMOLOGATION")["blocked_reason"] is None and dep["health"] == "ON_TRACK"
    # A slipped forecast is a risk; an overdue one is a delay.
    dep = await _set(client, dep, "IE_AM", planned_date="2027-03-01", forecast_date="2027-04-01")
    assert dep["health"] == "AT_RISK"
    dep = await _set(client, dep, "IE_AM", planned_date="2026-01-01", forecast_date=None)
    assert dep["health"] == "DELAYED"
    # Going back from done clears the completion date.
    dep = await _set(client, dep, "GTC_SENT", status="IN_PROGRESS")
    assert _m(dep, "GTC_SENT")["actual_date"] is None


def test_health_rules_and_delivery_window_math():
    from neocloud.domains.deployments.models import Deployment, DeploymentMilestone as M

    today = date(2026, 12, 1)
    dep = Deployment(code="X", name="x", gpu_model="B300", units=8, gpus_total=64, site_label="s", phase="PROCUREMENT",
                     commercial_release_date=date(2027, 6, 1))
    rfs = M(code="RFS", workstream="INSTALLATION", seq=1, name="rfs", status="NOT_STARTED", forecast_date=date(2027, 7, 15))
    assert service.health(dep, [rfs], today) == "DELAYED"  # later than the month promised to sales
    rfs.forecast_date = date(2027, 6, 30)
    assert service.health(dep, [rfs], today) == "ON_TRACK"
    assert service.add_months(date(2026, 8, 31), 6) == date(2027, 2, 28)
    ms = [M(code=c, workstream="COMPLIANCE", seq=i, name=c, status="DONE", actual_date=d) for i, (c, d) in enumerate(
        [("ORDER_CONFIRMED", date(2026, 12, 20)), ("P1_PAID", date(2027, 1, 10)), ("HOMOLOGATION", date(2026, 12, 5))])]
    w = service.delivery_window(ms)
    assert (w.clock_start, w.earliest, w.latest) == (date(2027, 1, 10), date(2027, 7, 10), date(2028, 2, 10))
    ms[1].status, ms[1].actual_date = "IN_PROGRESS", None
    assert service.delivery_window(ms) is None  # all three conditions are needed


async def test_delivery_window_appears_when_the_three_conditions_are_done(client: AsyncClient):
    dep = await _create(client)
    for code, d in (("HOMOLOGATION", "2026-12-05"), ("ORDER_CONFIRMED", "2026-12-20"), ("P1_PAID", "2027-01-10")):
        assert dep["window"] is None
        dep = await _set(client, dep, code, actual_date=d)
    assert dep["window"] == {"clock_start": "2027-01-10", "earliest": "2027-07-10", "latest": "2028-02-10"}


async def test_ready_for_service_closes_the_deployment_and_cannot_be_removed(client: AsyncClient):
    dep = await _create(client)
    r = await client.delete(f"{D}/{dep['id']}/milestones/{_m(dep, 'RFS')['id']}")
    assert r.status_code == 409
    dep = await _set(client, dep, "RFS", status="DONE")
    assert dep["phase"] == "READY" and dep["health"] == "READY" and _m(dep, "RFS")["actual_date"] == date.today().isoformat()


async def test_costs_are_for_supply_chain_finance_and_admin_only(client: AsyncClient):
    dep = await _create(client)
    cost = next(c for c in dep["costs"] if c["category"] == "FREIGHT")
    r = await client.patch(f"{D}/{dep['id']}/costs/{cost['id']}", json={"amount_planned": "180000", "currency": "BRL"})
    assert r.status_code == 200
    added = await client.post(f"{D}/{dep['id']}/costs", json={"category": "INSURANCE", "description": "Transit policy", "currency": "BRL",
                                                               "amount_planned": "50000", "status": "PAID"})
    assert added.status_code == 201 and any(c["paid_date"] for c in added.json()["costs"] if c["description"] == "Transit policy") is False
    for role, sees in ((Role.SUPPLY_CHAIN, True), (Role.FINANCE, True), (Role.OPERATIONS, False), (Role.EXECUTIVE, False)):
        _as(role)
        try:
            body = (await client.get(f"{D}/{dep['id']}")).json()
            assert (body["costs"] is not None) is sees, role
            assert (body["cost_totals"] is not None) is sees, role
            assert (await client.patch(f"{D}/{dep['id']}/costs/{cost['id']}", json={"notes": "x"})).status_code == (200 if sees else 403)
        finally:
            _admin()


async def test_sales_does_not_see_deployments_and_a_viewer_cannot_edit(client: AsyncClient):
    dep = await _create(client)
    _as(Role.SALES)
    try:
        assert (await client.get(D)).status_code == 403
        assert (await client.get(f"{D}/{dep['id']}")).status_code == 403
    finally:
        _admin()
    _as(Role.OPERATIONS)
    try:
        assert (await client.get(D)).status_code == 200
        assert (await client.patch(f"{D}/{dep['id']}", json={"owner": "x"})).status_code == 403
        assert (await client.post(f"{D}/{dep['id']}/updates", json={"body": "hi"})).status_code == 403
    finally:
        _admin()
    _as(Role.SUPPLY_CHAIN)
    try:
        assert (await client.post(f"{D}/{dep['id']}/updates", json={"body": "Positivo confirmed the GTC form"})).status_code == 201
    finally:
        _admin()
    got = (await client.get(f"{D}/{dep['id']}")).json()
    assert got["updates"][0]["body"].startswith("Positivo") and got["updates"][0]["author"] == "supply_chain@tensorbay.io"


async def test_commercial_release_feeds_the_availability_list_without_supplier_for_sales(client: AsyncClient):
    dep = await _create(client)
    assert (await client.get(f"{V1}/capacity/availability")).json() == []  # no release date yet: not offered
    r = await client.patch(f"{D}/{dep['id']}", json={"commercial_release_date": "2027-09-15"})
    assert r.status_code == 200 and r.json()["managed_availability"] is True
    line = (await client.get(f"{V1}/capacity/availability")).json()[0]
    assert (line["gpu_model"], line["cooling"], line["available_qty"], line["site"], line["available_from"]) == \
        ("HGX B300", "AIR", 512, "Brazil (São Paulo)", "2027-09-01")
    assert line["supplier"] == "Ascenty" and line["deployment_id"] == dep["id"]
    # Managed lines are edited in the deployment, not by hand.
    assert (await client.patch(f"{V1}/capacity/availability/{line['id']}", json={"available_qty": 8})).status_code == 409
    assert (await client.delete(f"{V1}/capacity/availability/{line['id']}")).status_code == 409
    # Sales sees GPUs, site and month but not the supplier, here and in the capacity check.
    _as(Role.SALES)
    try:
        seen = (await client.get(f"{V1}/capacity/availability")).json()[0]
        assert seen["supplier"] is None and seen["available_qty"] == 512
        chk = (await client.get(f"{V1}/capacity/check", params={"gpu_model": "HGX B300", "quantity": 8})).json()
        assert chk["listed"][0]["supplier"] is None and chk["listed_later"] == 512
    finally:
        _admin()
    # Moving the date moves the line; ready for service makes it available now; cancelling removes it.
    await client.patch(f"{D}/{dep['id']}", json={"commercial_release_date": "2027-11-02"})
    assert (await client.get(f"{V1}/capacity/availability")).json()[0]["available_from"] == "2027-11-01"
    await _set(client, dep, "RFS", status="DONE")
    assert (await client.get(f"{V1}/capacity/availability")).json()[0]["available_from"] is None
    cancelled = await client.patch(f"{D}/{dep['id']}", json={"cancelled": True})
    assert cancelled.json()["phase"] == "CANCELLED" and cancelled.json()["health"] == "CANCELLED"
    assert (await client.get(f"{V1}/capacity/availability")).json() == []


async def test_purchase_prices_are_masked_for_roles_without_cost_access(client: AsyncClient):
    dep = await _create(client)
    order = (await client.post(f"{V1}/capacity/orders", json={
        "reference": "Positivo contract", "gpu_model": "B300", "servers": 64, "unit_price_per_server": "806101.73",
        "total_value": "51590510.51", "payment_terms": "40% / 60%", "currency": "USD", "deployment_id": dep["id"]})).json()
    assert order["total_value"] == "51590510.51" and order["deployment_id"] == dep["id"]
    got = (await client.get(f"{D}/{dep['id']}")).json()
    assert got["orders"][0]["reference"] == "Positivo contract" and got["orders"][0]["total_value"] == "51590510.51"
    lot_id = order["lots"][0]["id"]
    await client.patch(f"{V1}/capacity/incoming/{lot_id}", json={"notes": "one lot"})
    for role in (Role.SALES, Role.OPERATIONS):
        _as(role)
        try:
            o = (await client.get(f"{V1}/capacity/orders/{order['id']}")).json()
            assert o["total_value"] is None and o["unit_price_per_server"] is None and o["payment_terms"] is None
            assert o["servers"] == 64  # quantities stay visible
            inc = (await client.get(f"{V1}/capacity/incoming/{lot_id}")).json()
            assert inc["unit_price"] is None
            assert all(x["unit_price"] is None for x in (await client.get(f"{V1}/capacity/incoming")).json())
        finally:
            _admin()
    _as(Role.OPERATIONS)
    try:
        assert (await client.get(f"{D}/{dep['id']}")).json()["orders"][0]["total_value"] is None
    finally:
        _admin()
    _as(Role.SUPPLY_CHAIN)
    try:
        assert (await client.get(f"{V1}/capacity/orders/{order['id']}")).json()["total_value"] == "51590510.51"
    finally:
        _admin()


async def test_parties_and_custom_milestones_can_be_changed(client: AsyncClient):
    dep = await _create(client)
    r = await client.post(f"{D}/{dep['id']}/parties", json={"name": "Seguradora X", "role": "INSURER"})
    assert r.status_code == 201 and len(r.json()["parties"]) == 5
    pid = next(p["id"] for p in r.json()["parties"] if p["role"] == "INSURER")
    r = await client.patch(f"{D}/{dep['id']}/parties/{pid}", json={"contract_ref": "Policy 123"})
    assert next(p for p in r.json()["parties"] if p["id"] == pid)["contract_ref"] == "Policy 123"
    assert len((await client.delete(f"{D}/{dep['id']}/parties/{pid}")).json()["parties"]) == 4
    r = await client.post(f"{D}/{dep['id']}/milestones", json={"workstream": "LOGISTICS", "name": "Customs broker engaged"})
    assert r.status_code == 201 and r.json()["milestones"][-1]["name"] == "Customs broker engaged" or any(
        m["name"] == "Customs broker engaged" for m in r.json()["milestones"])
    custom = next(m for m in r.json()["milestones"] if m["name"] == "Customs broker engaged")
    assert len((await client.delete(f"{D}/{dep['id']}/milestones/{custom['id']}")).json()["milestones"]) == len(templates.OWN_HARDWARE)


async def test_the_new_role_is_assignable_and_supplier_roles_exist(client: AsyncClient):
    assert Role.SUPPLY_CHAIN.value == "SUPPLY_CHAIN"
    from neocloud.auth.rbac import Permission
    assert Permission.SUPPLY_COST_READ in ROLE_PERMISSIONS[Role.SUPPLY_CHAIN]
    assert Permission.SUPPLY_COST_READ in ROLE_PERMISSIONS[Role.FINANCE]
    sales = ROLE_PERMISSIONS[Role.SALES] | ROLE_PERMISSIONS[Role.SALES_MANAGER]
    assert Permission.SUPPLY_COST_READ not in sales and Permission.DEPLOYMENT_READ not in sales and Permission.SUPPLIER_READ not in sales
    s = await client.post(f"{V1}/suppliers", json={"name": "Bull", "tier": "INTEGRATOR", "country": "BR"})
    assert s.status_code == 201 and s.json()["tier"] == "INTEGRATOR"


async def test_payment_steps_and_cost_lines_follow_each_other(client: AsyncClient):
    dep = await _create(client)
    got = await _set(client, dep, "P1_PAID", actual_date="2027-01-15")
    c1 = next(c for c in got["costs"] if c["milestone_code"] == "P1_PAID")
    c2 = next(c for c in got["costs"] if c["milestone_code"] == "P2_PAID")
    assert (c1["status"], c1["paid_date"], c1["amount_paid"]) == ("PAID", "2027-01-15", c1["amount_planned"])
    assert c2["status"] == "PLANNED"
    got = await _set(client, dep, "P1_PAID", status="IN_PROGRESS")  # reopened: the automatic payment is undone
    assert next(c for c in got["costs"] if c["milestone_code"] == "P1_PAID")["status"] == "PLANNED"
    r = await client.patch(f"{D}/{dep['id']}/costs/{c2['id']}", json={"status": "PAID", "paid_date": "2027-03-01", "fx_note": "R$ 1 at PTAX 5.40"})
    assert r.status_code == 200, r.text
    p2 = _m(r.json(), "P2_PAID")
    assert (p2["status"], p2["actual_date"]) == ("DONE", "2027-03-01")


async def test_lot_shipment_dates_close_the_logistics_steps(client: AsyncClient):
    dep = await _create(client)
    order = (await client.post(f"{V1}/capacity/orders", json={
        "reference": "Positivo", "gpu_model": "B300", "servers": 64, "deployment_id": dep["id"]})).json()
    lot = order["lots"][0]
    r = await client.patch(f"{V1}/capacity/orders/{order['id']}/lots/{lot['id']}", json={
        "actual_delivery": "2027-08-10", "carrier": "TNT", "tracking_ref": "BR123", "shipped_on": "2027-08-20"})
    assert r.status_code == 200, r.text
    assert r.json()["lots"][0]["carrier"] == "TNT"
    got = (await client.get(f"{D}/{dep['id']}")).json()
    assert (_m(got, "DELIVERED_MAO")["status"], _m(got, "DELIVERED_MAO")["actual_date"]) == ("DONE", "2027-08-10")
    assert (_m(got, "SHIPPED")["status"], _m(got, "SHIPPED")["actual_date"]) == ("DONE", "2027-08-20")
    assert _m(got, "AT_DC")["status"] != "DONE"
    _as(Role.SALES)
    try:
        o = (await client.get(f"{V1}/capacity/orders/{order['id']}")).json()
        assert o["lots"][0]["carrier"] is None and o["lots"][0]["tracking_ref"] is None
    finally:
        _admin()
