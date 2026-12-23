import { Suspense, lazy, type ReactElement } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import AppLayout from './components/AppLayout';
import RequireAuth from './components/RequireAuth';
import { Spinner } from './components/ui';
import Login from './pages/Login';
import Callback from './pages/Callback';
import Customers from './pages/Customers';
import CustomerDetail from './pages/CustomerDetail';
import Sales from './pages/Sales';
import Leads from './pages/Leads';
import EmailSync from './pages/EmailSync';
import EmailOAuthCallback from './pages/EmailOAuthCallback';
import Catalog from './pages/Catalog';
import Contracts from './pages/Contracts';
import ContractDetail from './pages/ContractDetail';
import OpportunityDetail from './pages/OpportunityDetail';
import Inventory from './pages/Inventory';
import Suppliers from './pages/Suppliers';
import Capacity from './pages/Capacity';
import Reservations from './pages/Reservations';
import Economics from './pages/Economics';
import Admin from './pages/Admin';
import Deployments from './pages/Deployments';
import DeploymentDetail from './pages/DeploymentDetail';
import Procurement from './pages/Procurement';
import Referrals from './pages/Referrals';
import Pricing from './pages/Pricing';
import { config } from './config';
import CustomerIntake from './pages/CustomerIntake';
import ReferralForm from './pages/ReferralForm';

// Dashboard pulls in recharts — code-split it so other routes stay lean.
const Dashboard = lazy(() => import('./pages/Dashboard'));

// Pages kept for later but out of the menu: they send people back to the dashboard unless switched on.
const legacy = (page: ReactElement): ReactElement => (config.showLegacy ? page : <Navigate to="/" replace />);

export default function App(): ReactElement {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/callback" element={<Callback />} />
      {/* Public: the customer fills in their Order Form data with a private link. */}
      <Route path="/intake/:token" element={<CustomerIntake />} />
      {/* Public: a referral partner indicates a customer (the link carries the partner code). */}
      <Route path="/refer" element={<ReferralForm />} />
      <Route path="/refer/:code" element={<ReferralForm />} />

      <Route
        element={
          <RequireAuth>
            <AppLayout />
          </RequireAuth>
        }
      >
        <Route index element={<Suspense fallback={<Spinner label="Loading dashboard…" />}><Dashboard /></Suspense>} />
        <Route path="customers" element={<Customers />} />
        <Route path="customers/:id" element={<CustomerDetail />} />
        <Route path="leads" element={<Leads />} />
        <Route path="email" element={<EmailSync />} />
        <Route path="email/oauth/callback" element={<EmailOAuthCallback />} />
        <Route path="sales" element={<Sales />} />
        <Route path="opportunities/:id" element={<OpportunityDetail />} />
        <Route path="pricing" element={<Pricing />} />
        <Route path="referrals" element={<Referrals />} />
        <Route path="catalog" element={legacy(<Catalog />)} />
        <Route path="contracts" element={legacy(<Contracts />)} />
        <Route path="contracts/:id" element={legacy(<ContractDetail />)} />
        <Route path="deployments" element={<Deployments />} />
        <Route path="deployments/:id" element={<DeploymentDetail />} />
        <Route path="procurement" element={<Procurement />} />
        <Route path="inventory" element={<Inventory />} />
        <Route path="suppliers" element={<Suppliers />} />
        <Route path="capacity" element={<Capacity />} />
        <Route path="reservations" element={legacy(<Reservations />)} />
        <Route path="economics" element={<Economics />} />
        {/* The old AI Documents page is gone: documents are generated from each opportunity. */}
        <Route path="documents" element={<Navigate to="/sales" replace />} />
        <Route path="admin" element={<Admin />} />
      </Route>

      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
