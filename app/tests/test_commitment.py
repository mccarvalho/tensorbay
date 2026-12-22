"""From SIGNED on a deal holds its GPUs: they leave the availability list; blocked if there is not enough."""
from httpx import AsyncClient

V1 = "/v1"
S = f"{V1}/sales/opportunities"


async def _line(client, qty=512, **over) -> dict:
    body = {"gpu_model": "B300", "cooling": "AIR", "site": "Brazil", "total_qty": qty, "available_qty": qty, **over}
    r = await client.post(f"{V1}/capacity/availability", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def _opp(client, qty=256) -> dict:
    cid = (await client.post(f"{V1}/customers", json={"legal_name": f"C{qty}", "status": "PROSPECT"})).json()["id"]
    r = await client.post(S, json={"customer_id": cid, "gpu_model": "HGX B300", "quantity": qty, "duration_months": 36,
                                   "commercial_model": "GPU_MONTHLY", "expected_mrr": "1", "probability": 10})
    assert r.status_code == 201, r.text
    return r.json()


async def _avail(client, line_id) -> int:
    rows = (await client.get(f"{V1}/capacity/availability")).json()
    return next(r["available_qty"] for r in rows if r["id"] == line_id)


async def test_signing_requires_a_line_then_takes_the_gpus_and_going_back_returns_them(client: AsyncClient):
    line, opp = await _line(client), await _opp(client)
    r = await client.patch(f"{S}/{opp['id']}", json={"sales_stage": "SIGNED"})
    assert r.status_code == 422 and "AVAILABILITY_LINE_REQUIRED" in r.text
    opts = (await client.get(f"{S}/{opp['id']}/availability-options")).json()
    assert [o["id"] for o in opts] == [line["id"]] and opts[0]["fits"] and opts[0]["needed"] == 256
    r = await client.patch(f"{S}/{opp['id']}", json={"sales_stage": "SIGNED", "availability_offer_id": line["id"]})
    assert r.status_code == 200 and r.json()["committed_qty"] == 256
    assert await _avail(client, line["id"]) == 256
    await client.patch(f"{S}/{opp['id']}", json={"sales_stage": "WON"})  # later stages keep holding, no double count
    assert await _avail(client, line["id"]) == 256
    await client.patch(f"{S}/{opp['id']}", json={"sales_stage": "UNDER_REVIEW"})
    assert await _avail(client, line["id"]) == 512
    assert (await client.get(f"{S}/{opp['id']}")).json()["committed_qty"] is None


async def test_not_enough_availability_blocks_and_lost_or_delete_release(client: AsyncClient):
    line = await _line(client, qty=256)
    a, b = await _opp(client, 256), await _opp(client, 256)
    assert (await client.patch(f"{S}/{a['id']}", json={"sales_stage": "SIGNED", "availability_offer_id": line["id"]})).status_code == 200
    r = await client.patch(f"{S}/{b['id']}", json={"sales_stage": "SIGNED", "availability_offer_id": line["id"]})
    assert r.status_code == 409 and "AVAILABILITY_INSUFFICIENT" in r.text
    assert (await client.get(f"{S}/{b['id']}")).json()["sales_stage"] != "SIGNED"
    assert (await client.delete(f"{V1}/capacity/availability/{line['id']}")).status_code == 409  # held by a signed deal
    await client.patch(f"{S}/{a['id']}", json={"sales_stage": "LOST"})
    assert await _avail(client, line["id"]) == 256
    assert (await client.patch(f"{S}/{b['id']}", json={"sales_stage": "SIGNED", "availability_offer_id": line["id"]})).status_code == 200
    assert (await client.delete(f"{S}/{b['id']}")).status_code == 204
    assert await _avail(client, line["id"]) == 256


async def test_hold_keeps_units_and_deployment_resync_keeps_what_deals_hold(client: AsyncClient):
    from tests.test_deployments import POSITIVO
    dep = (await client.post(f"{V1}/deployments", json={**POSITIVO, "commercial_release_date": "2027-05-01"})).json()
    line = next(r for r in (await client.get(f"{V1}/capacity/availability")).json() if r["deployment_id"] == dep["id"])
    opp = await _opp(client, 256)
    await client.patch(f"{S}/{opp['id']}", json={"sales_stage": "SIGNED", "availability_offer_id": line["id"]})
    await client.patch(f"{S}/{opp['id']}", json={"sales_stage": "ON_HOLD"})
    assert await _avail(client, line["id"]) == 256
    await client.patch(f"{V1}/deployments/{dep['id']}", json={"notes": "touch"})  # re-syncs the managed line
    assert await _avail(client, line["id"]) == 256
    r = await client.patch(f"{V1}/deployments/{dep['id']}", json={"commercial_release_date": None})
    assert r.status_code == 409


async def test_handover_creates_inventory_assets_and_signed_deals_allocate_them(client: AsyncClient):
    from tests.test_deployments import POSITIVO
    dep = (await client.post(f"{V1}/deployments", json={**POSITIVO, "units": 4, "commercial_release_date": "2027-05-01",
                                                         "purchase_total_usd": None})).json()
    rows = ["server_serial,gpu_serial,rack"] + [f"SRV{s},GPU{s}-{g},A" for s in range(1, 5) for g in range(1, 9)]
    bad = await client.post(f"{V1}/deployments/{dep['id']}/handover", json={"csv": "\n".join(rows[:-8])})
    assert bad.status_code == 422 and "24" in bad.text  # 3 servers of 4: needs confirmation
    ok = await client.post(f"{V1}/deployments/{dep['id']}/handover", json={"csv": "\n".join(rows)})
    assert ok.status_code == 200, ok.text
    assert ok.json()["servers"] == 4 and ok.json()["gpus"] == 32
    assert (await client.post(f"{V1}/deployments/{dep['id']}/handover", json={"csv": "\n".join(rows)})).status_code == 409
    gpus = (await client.get(f"{V1}/inventory/gpus?limit=500")).json()
    mine = [g for g in gpus if g["serial_number"].startswith("GPU")]
    assert len(mine) == 32 and all(g["commercial_status"] == "AVAILABLE" and g["supplier"] == "Positivo" for g in mine)
    line = next(r for r in (await client.get(f"{V1}/capacity/availability")).json() if r["deployment_id"] == dep["id"])
    opp = await _opp(client, 16)
    await client.patch(f"{S}/{opp['id']}", json={"sales_stage": "SIGNED", "availability_offer_id": line["id"]})
    mine = [g for g in (await client.get(f"{V1}/inventory/gpus?limit=500")).json() if g["serial_number"].startswith("GPU")]
    assert sum(g["commercial_status"] == "ALLOCATED" for g in mine) == 16
    await client.patch(f"{S}/{opp['id']}", json={"sales_stage": "LOST"})
    mine = [g for g in (await client.get(f"{V1}/inventory/gpus?limit=500")).json() if g["serial_number"].startswith("GPU")]
    assert all(g["commercial_status"] == "AVAILABLE" for g in mine)
