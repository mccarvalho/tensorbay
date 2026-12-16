// Supply Chain: purchase orders and their delivery lots (moved here from the Capacity page).
import { SectionHeader } from '../components/ui';
import { SupplyOrdersSection } from './SupplyOrders';

export default function Procurement() {
  return (
    <div className="flex flex-col gap-6">
      <SectionHeader eyebrow="SUPPLY CHAIN · PROCUREMENT" title="Procurement"
        description="Purchase orders and delivery lots. Link each order to its deployment. Prices are visible only to Supply Chain, Finance and administrators." />
      <SupplyOrdersSection />
    </div>
  );
}
