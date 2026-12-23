"""Meeting adjustments: edit/delete leads, AE/AM/referral, price per GPU-hour and MRR, price range, paid, data center address."""
from decimal import Decimal

from httpx import AsyncClient

from neocloud.auth.dependencies import CurrentUser, get_current_user
from neocloud.auth.rbac import ROLE_PERMISSIONS, Role
from neocloud.main import app

V1 = "/v1"
S = f"{V1}/sales/opportunities"


def _as(role: Role):
    app.dependency_overrides[get_current_user] = lambda: CurrentUser(
        subject=f"{role}-user", email=f"{role.lower()}@tensorbay.io", roles=[role], permissions=set(ROLE_PERMISSIONS[role]))


def _admin():
    app.dependency_overrides.pop(get_current_user, None)


async def _cust(client, name="Adj Co") -> str:
    return (await client.post(f"{V1}/customers", json={"legal_name": name, "status": "PROSPECT"})).json()["id"]


async def _opp(client, **over) -> dict:
    body = {"customer_id": await _cust(client), "gpu_model": "B300", "quantity": 256, "duration_months": 36,
            "commercial_model": "GPU_MONTHLY", "probability": 10, **over}
    r = await client.post(S, json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def test_lead_can_be_edited_and_deleted_unless_converted(client: AsyncClient):
    lead = (await client.post(f"{V1}/leads", json={"name": "Old Name", "email": "x@y.io"})).json()
    r = await client.patch(f"{V1}/leads/{lead['id']}", json={"name": "New Name", "company": "Acme", "gpu_count": 64, "email": "NEW@Y.io"})
    assert r.status_code == 200 and (r.json()["name"], r.json()["company"], r.json()["email"]) == ("New Name", "Acme", "new@y.io")
    assert (await client.patch(f"{V1}/leads/{lead['id']}", json={"name": ""})).status_code == 422
    assert (await client.delete(f"{V1}/leads/{lead['id']}")).status_code == 204
    assert (await client.get(f"{V1}/leads/{lead['id']}")).status_code == 404
    kept = (await client.post(f"{V1}/leads", json={"name": "Won Lead", "email": "w@y.io"})).json()
    assert (await client.post(f"{V1}/leads/{kept['id']}/convert", json={"create_opportunity": False})).status_code == 200
    assert (await client.delete(f"{V1}/leads/{kept['id']}")).status_code == 409


async def test_ae_am_and_referral_on_the_deal(client: AsyncClient):
    ref = await client.post(f"{V1}/sales/referrals", json={"name": "Partner One", "email": "p@one.io"})
    assert ref.status_code == 201 and ref.json()["type"] == "FINDER"
    assert (await client.post(f"{V1}/sales/referrals", json={"name": "partner one"})).status_code == 409
    people = (await client.get(f"{V1}/sales/people")).json()
    assert any(p["id"] == ref.json()["id"] for p in people) and "base_salary" not in people[0]
    opp = await _opp(client, expected_mrr="1000", ae_id="ae-1", am_id="am-1", referral_id=ref.json()["id"])
    assert (opp["ae_id"], opp["am_id"], opp["referral_id"]) == ("ae-1", "am-1", ref.json()["id"])
    moved = (await client.patch(f"{S}/{opp['id']}", json={"am_id": None})).json()
    assert moved["am_id"] is None and moved["ae_id"] == "ae-1"


async def test_price_per_gpu_hour_sets_the_mrr_and_follows_quantity(client: AsyncClient):
    opp = await _opp(client, price_per_gpu_hour="4.5")  # no MRR given
    assert Decimal(opp["expected_mrr"]) == Decimal("256") * Decimal("4.5") * 730
    r = (await client.patch(f"{S}/{opp['id']}", json={"quantity": 512})).json()
    assert Decimal(r["expected_mrr"]) == Decimal("512") * Decimal("4.5") * 730
    r = (await client.patch(f"{S}/{opp['id']}", json={"price_per_gpu_hour": "5"})).json()
    assert Decimal(r["expected_mrr"]) == Decimal("512") * 5 * 730
    bad = await client.post(S, json={"customer_id": await _cust(client, "NoPrice"), "gpu_model": "B300", "quantity": 8,
                                      "duration_months": 12, "commercial_model": "GPU_MONTHLY"})
    assert bad.status_code == 422  # neither a price nor an MRR


async def test_price_range_proposes_the_maximum_and_a_lower_price_needs_an_admin(client: AsyncClient):
    for model, lo, hi in (("B300", "3.0", "5.0"), ("B300", "3.5", "6.0")):
        r = await client.post(f"{V1}/capacity/availability", json={
            "gpu_model": model, "site": f"S{lo}", "total_qty": 512, "available_qty": 512,
            "min_price_per_gpu_hour": lo, "max_price_per_gpu_hour": hi})
        assert r.status_code == 201, r.text
    assert (await client.post(f"{V1}/capacity/availability", json={
        "gpu_model": "B300", "site": "X", "total_qty": 8, "available_qty": 8,
        "min_price_per_gpu_hour": "9", "max_price_per_gpu_hour": "1"})).status_code == 422
    rng = (await client.get(f"{V1}/capacity/availability/price-range", params={"gpu_model": "HGX B300 air"})).json()
    assert (Decimal(rng["min_price"]), Decimal(rng["max_price"]), rng["lines"]) == (Decimal("3.0"), Decimal("6.0"), 2)
    assert (await client.get(f"{V1}/capacity/availability/price-range", params={"gpu_model": "H200"})).json()["lines"] == 0

    _as(Role.SALES)
    try:
        cid = await _cust(client, "Low Price Co")
        r = await client.post(S, json={"customer_id": cid, "gpu_model": "B300", "quantity": 256, "duration_months": 36,
                                       "commercial_model": "GPU_MONTHLY", "price_per_gpu_hour": "2.5"})
        low = r.json()
        assert r.status_code == 201 and low["price_status"] == "PENDING"
        blocked = await client.patch(f"{S}/{low['id']}", json={"sales_stage": "KYC_SCREENING"})
        assert blocked.status_code == 422 and "administrator" in blocked.text
        ok = await client.post(S, json={"customer_id": cid, "gpu_model": "B300", "quantity": 256, "duration_months": 36,
                                        "commercial_model": "GPU_MONTHLY", "price_per_gpu_hour": "3.0"})
        assert ok.json()["price_status"] is None  # at the lowest minimum: no approval
        assert (await client.post(f"{S}/{low['id']}/approve-price")).status_code == 403
    finally:
        _admin()
    approved = await client.post(f"{S}/{low['id']}/approve-price")
    assert approved.status_code == 200 and approved.json()["price_status"] == "APPROVED"
    assert (await client.patch(f"{S}/{low['id']}", json={"sales_stage": "KYC_SCREENING"})).status_code == 200
    # An admin saving a low price approves it; raising it above the floor clears the flag.
    adm = await _opp(client, price_per_gpu_hour="1")
    assert adm["price_status"] == "APPROVED"
    assert (await client.patch(f"{S}/{adm['id']}", json={"price_per_gpu_hour": "4"})).json()["price_status"] is None


async def test_paid_is_independent_of_the_stage(client: AsyncClient):
    opp = await _opp(client, expected_mrr="1000", duration_months=12)
    assert opp["payment_status"] == "UNPAID" and opp["paid_amount"] is None
    assert (await client.patch(f"{S}/{opp['id']}", json={"payment_status": "PARTIAL"})).status_code == 422
    part = (await client.patch(f"{S}/{opp['id']}", json={"payment_status": "PARTIAL", "paid_amount": "4000"})).json()
    assert part["payment_status"] == "PARTIAL" and Decimal(part["paid_amount"]) == 4000 and part["sales_stage"] == "NEW_LEAD"
    paid = (await client.patch(f"{S}/{opp['id']}", json={"payment_status": "PAID", "paid_amount": None})).json()
    assert paid["payment_status"] == "PAID" and Decimal(paid["paid_amount"]) == 12000 and paid["paid_date"]
    back = (await client.patch(f"{S}/{opp['id']}", json={"payment_status": "UNPAID"})).json()
    assert back["paid_amount"] is None and back["paid_date"] is None


async def test_datacenter_address_is_shown_on_the_availability_line(client: AsyncClient):
    region = (await client.post(f"{V1}/inventory/regions", json={"code": "BR", "name": "Brazil"})).json()
    dc = await client.post(f"{V1}/inventory/datacenters", json={
        "region_id": region["id"], "code": "ASC-SP1", "name": "Ascenty SP1", "address_line": "Rua X, 100",
        "city": "Sao Paulo", "state": "SP", "postal_code": "01000-000", "country": "Brazil"})
    assert dc.status_code == 201 and dc.json()["city"] == "Sao Paulo"
    line = (await client.post(f"{V1}/capacity/availability", json={
        "gpu_model": "B300", "site": "Brazil", "total_qty": 64, "available_qty": 64, "datacenter_id": dc.json()["id"]})).json()
    assert line["datacenter_name"] == "Ascenty SP1" and line["address"] == "Rua X, 100, Sao Paulo, SP, 01000-000, Brazil"
    own = (await client.patch(f"{V1}/capacity/availability/{line['id']}", json={"address": "Own address"})).json()
    assert own["address"] == "Own address"
    assert (await client.post(f"{V1}/capacity/availability", json={
        "gpu_model": "B300", "site": "Y", "available_qty": 8, "datacenter_id": "nope"})).status_code == 422
