"""Checklists a new deployment starts with.

The own-hardware template follows the Positivo purchase contract (conformity, payments, delivery in Manaus)
and the Ascenty MSA (Service Request, Delivery Email, power billing). Each milestone names the clause it
comes from, so the person updating it can check the contract. Teams edit, add or remove milestones per deployment.
"""

from __future__ import annotations

from dataclasses import dataclass

# Workstreams in the order they are shown.
WORKSTREAMS: list[tuple[str, str]] = [
    ("COMPLIANCE", "Conformity and order"),
    ("PROCUREMENT", "Purchase and payments"),
    ("MANUFACTURING", "Manufacturing"),
    ("LOGISTICS", "Logistics"),
    ("ENERGY_DC", "Energy and data center"),
    ("INSTALLATION", "Installation and go-live"),
]


@dataclass(frozen=True)
class M:
    code: str
    workstream: str
    name: str
    owner: str | None = None
    clause: str | None = None
    gate: bool = False
    note: str | None = None


OWN_HARDWARE: list[M] = [
    # Conformity and order (Positivo 2.2.1, 12.1)
    M("GTC_SENT", "COMPLIANCE", "GTC form (Annexes II and III) sent", "TensorBay Compliance", "Positivo 2.2.1.1",
      note="Due within 5 business days of each request from Positivo, the manufacturers or authorities."),
    M("GTC_APPROVED", "COMPLIANCE", "GTC form approved by Supermicro", "Supermicro / Positivo", "Positivo 2.2.1"),
    M("EXPORT_AUTH", "COMPLIANCE", "Export authorizations obtained (BIS)", "Positivo / Supermicro", "Positivo 2.2.1.2"),
    M("HOMOLOGATION", "COMPLIANCE", "Homologation concluded (written notice from Positivo)", "Positivo", "Positivo 2.2.1.2, 12.1",
      gate=True, note="One of the three conditions that start the 6 to 13 month delivery period. New document requests suspend the period."),
    M("IE_AM", "COMPLIANCE", "State registration (IE-AM) active", "Finance", "Positivo 2.2.2",
      note="Required to confirm the order. If it is lost, the price is revised to include the lost tax benefits."),
    M("ORDER_CONFIRMED", "COMPLIANCE", "Order confirmed (written notice from Positivo)", "Positivo", "Positivo 2.2.1",
      gate=True, note="GTC approval plus export authorization. Starts installment 1 and the delivery period."),
    # Purchase and payments (Positivo 2.2, 3.4, 9.3, 12.3, 14)
    M("CONTRACT_POSITIVO", "PROCUREMENT", "Positivo purchase contract signed", "Supply Chain", "Positivo contract"),
    M("P1_PAID", "PROCUREMENT", "Installment 1 paid (40%)", "Finance", "Positivo 2.2(a)", gate=True,
      note="Within 5 business days of the order confirmation. Cancelling the order after confirmation forfeits it (14.1)."),
    M("AVAIL_NOTICE", "PROCUREMENT", "Positivo reports availability for invoicing", "Positivo", "Positivo 2.2(b)"),
    M("P2_PAID", "PROCUREMENT", "Installment 2 paid (60%)", "Finance", "Positivo 2.2(b), 14.1",
      note="Within 10 business days of the notice. Invoice and release only after full payment. Paying late forfeits installment 1."),
    M("CONTRACT_BULL", "PROCUREMENT", "Installation and go-live contract (Bull)", "Supply Chain",
      note="Scope pending Bull's proposal."),
    M("INSURANCE", "PROCUREMENT", "Insurance in force (equipment, transit, data center)", "Supply Chain", "Positivo 12.3",
      note="Risk passes to TensorBay when the servers are delivered in Manaus."),
    M("SW_LICENSES", "PROCUREMENT", "Software licenses and support ordered", "Supply Chain", "Positivo 9.3",
      note="Firmware and software are licensed directly by the manufacturer."),
    M("WARRANTY_ONSITE", "PROCUREMENT", "On-site warranty 24x7 contracted", "Supply Chain", "Positivo 3.4",
      note="Not included in the purchase: 36 months of parts exchange only."),
    # Manufacturing
    M("ALLOCATION", "MANUFACTURING", "Manufacturer allocation confirmed (Supermicro / NVIDIA)", "Supermicro / Positivo", "Positivo 12.1"),
    M("PROD_START", "MANUFACTURING", "Production started (Zona Franca de Manaus)", "Positivo", "Positivo 1.1"),
    M("PROD_DONE", "MANUFACTURING", "Production and quality check complete", "Positivo"),
    # Logistics
    M("RECEIVING_SCHEDULED", "LOGISTICS", "Receiving in Manaus scheduled, authorized recipients named", "Supply Chain", "Positivo 12.2.1"),
    M("DELIVERED_MAO", "LOGISTICS", "Delivered in Manaus", "Positivo", "Positivo 12.2, 12.3", gate=True,
      note="Risk and ownership pass to TensorBay. Freight to Manaus is included in the price."),
    M("INSPECTION", "LOGISTICS", "Inspection done (5 business days)", "Supply Chain", "Positivo 5.2",
      note="Report any non-conformity in writing within 5 business days or the servers count as accepted."),
    M("FISCAL_PLAN", "LOGISTICS", "Fiscal plan Manaus to São Paulo (transfer invoice, ICMS)", "Supply Chain + Finance", "Positivo 2.5.3, 12.2",
      note="Any movement out of Amazonas is TensorBay's fiscal and logistic responsibility."),
    M("FREIGHT_CONTRACT", "LOGISTICS", "Freight Manaus to São Paulo contracted", "Supply Chain"),
    M("SHIPPED", "LOGISTICS", "Shipped from Manaus", "Supply Chain"),
    M("AT_DC", "LOGISTICS", "Received at the data center", "Supply Chain"),
    # Energy and data center (Ascenty MSA)
    M("POWER_SIZING", "ENERGY_DC", "Power sized (kW) for the servers", "Supply Chain",
      note="The estimate is on the deployment. The Service Request states the contracted power in kW or kVA."),
    M("DC_MSA", "ENERGY_DC", "Data center MSA signed", "Supply Chain", "Ascenty MSA"),
    M("DC_SERVICE_REQUEST", "ENERGY_DC", "Service Request signed (space, contracted power, term, fees)", "Supply Chain", "Ascenty MSA 3.1, 4.3.2",
      gate=True),
    M("DC_SETUP_PAID", "ENERGY_DC", "Setup fee paid", "Finance", "Ascenty MSA 5.1", note="Invoiced after the Service Request, due in 15 days."),
    M("DC_READY", "ENERGY_DC", "Environment prepared (racks, power, cooling)", "Ascenty", "Ascenty MSA 11"),
    M("DC_NETWORK", "ENERGY_DC", "Connectivity and cross-connects ready", "Ascenty / Supply Chain"),
    M("DC_DELIVERY_EMAIL", "ENERGY_DC", "Delivery Email received and accepted", "Supply Chain", "Ascenty MSA 3.1.1, 11.1, 11.2", gate=True,
      note="Accept or contest within 5 calendar days. It starts the term and the billing. If TensorBay delays the start, "
           "the full monthly fee is billed 15 days after the notice: time it with the arrival of the servers."),
    M("DC_POWER_BILLING", "ENERGY_DC", "Power billing set up and contracted kW checked", "Supply Chain + Finance", "Ascenty MSA 4.3, Annex I",
      note="Power is passed through at cost: consumption, other charges and unavoidable costs, plus a fee for exceeding the contracted power."),
    # Installation and go-live (Bull)
    M("INSTALL_PLAN", "INSTALLATION", "Installation scope and schedule agreed", "Bull"),
    M("RACKING", "INSTALLATION", "Racking and cabling", "Bull"),
    M("POWER_ON", "INSTALLATION", "Power-on and burn-in", "Bull"),
    M("NETWORK_OS", "INSTALLATION", "Network, operating system image and drivers", "Bull"),
    M("ACCEPTANCE_TESTS", "INSTALLATION", "Acceptance tests (fabric, GEMM, thermal, storage)", "Bull / Supply Chain"),
    M("FIRST_TOKEN", "INSTALLATION", "First token processed", "Bull"),
    M("RFS", "INSTALLATION", "Ready for Service", "Supply Chain", gate=True,
      note="Closes the deployment: the capacity is offered as available now and can be handed to Inventory."),
]

CLOUD_PROVIDER: list[M] = [
    M("CLOUD_CONTRACT", "PROCUREMENT", "Capacity contract signed", "Supply Chain"),
    M("CLOUD_QUOTA", "PROCUREMENT", "Region and quota confirmed by the provider", "Supply Chain"),
    M("CLOUD_PAYMENT", "PROCUREMENT", "First payment made", "Finance"),
    M("CLOUD_PROVISION", "INSTALLATION", "Capacity provisioned by the provider", "Provider"),
    M("CLOUD_VALIDATION", "INSTALLATION", "Validation tests", "Supply Chain"),
    M("RFS", "INSTALLATION", "Ready for Service", "Supply Chain", gate=True,
      note="The capacity is offered as available now."),
]

# (category, description, currency, supplier hint, milestone code)
OWN_HARDWARE_COSTS: list[tuple[str, str, str, str | None, str | None]] = [
    ("DC_SETUP", "Data center setup fee (Service Request)", "BRL", None, "DC_SETUP_PAID"),
    ("DC_MONTHLY", "Data center monthly fee (MRC)", "BRL", None, "DC_DELIVERY_EMAIL"),
    ("POWER", "Power pass-through (Annex I), estimate", "BRL", None, "DC_POWER_BILLING"),
    ("FREIGHT", "Freight Manaus to São Paulo", "BRL", None, "FREIGHT_CONTRACT"),
    ("INSURANCE", "Insurance (equipment and transit)", "BRL", None, "INSURANCE"),
    ("SOFTWARE_LICENSES", "Software licenses and support", "USD", None, "SW_LICENSES"),
    ("WARRANTY", "On-site warranty 24x7", "USD", None, "WARRANTY_ONSITE"),
    ("INSTALLATION", "Installation and go-live", "BRL", "Bull", "CONTRACT_BULL"),
    ("TAXES_CUSTOMS", "Taxes and fiscal costs (transfer, ICMS)", "BRL", None, "FISCAL_PLAN"),
]
CLOUD_COSTS: list[tuple[str, str, str, str | None, str | None]] = [
    ("OTHER", "Cloud capacity commitment", "USD", None, "CLOUD_PAYMENT"),
]

TEMPLATES = {"OWN_HARDWARE": OWN_HARDWARE, "CLOUD_PROVIDER": CLOUD_PROVIDER}
COST_TEMPLATES = {"OWN_HARDWARE": OWN_HARDWARE_COSTS, "CLOUD_PROVIDER": CLOUD_COSTS}

# Contract rule: delivery takes 6 to 13 months from the last of these three (Positivo 12.1).
CLOCK_CODES = ("ORDER_CONFIRMED", "P1_PAID", "HOMOLOGATION")
DELIVERY_MONTHS = (6, 13)
