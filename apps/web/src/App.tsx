import { useEffect } from "react";
import { Route, Routes, useNavigate } from "react-router-dom";

import Layout from "./components/Layout";
import { useThemeSetting } from "./components/useTheme";
import AssistantPage from "./features/assistant/AssistantPage";
import CapturePage from "./features/capture/CapturePage";
import CategoriesPage from "./features/categories/CategoriesPage";
import DashboardPage from "./features/dashboard/DashboardPage";
import InventoryPage from "./features/inventory/InventoryPage";
import KnowledgePage from "./features/knowledge/KnowledgePage";
import ItemsPage from "./features/items/ItemsPage";
import LocationsPage from "./features/locations/LocationsPage";
import OnboardingPage from "./features/onboarding/OnboardingPage";
import { takeFreshSetup } from "./features/onboarding/logic";
import AddFromPhotoPage from "./features/photos/AddFromPhotoPage";
import ScanPage from "./features/scan/ScanPage";
import SettingsPage from "./features/settings/SettingsPage";
import TagsPage from "./features/tags/TagsPage";
import WalkthroughPage from "./features/walkthrough/WalkthroughPage";

export default function App() {
  const navigate = useNavigate();
  // motiv platí i pro stránky mimo hlavní rozvržení (dotazník přes celou obrazovku)
  useThemeSetting();
  // hned po vytvoření prvního účtu nabídni dotazník (jinak ho nabízí pruh na přehledu)
  useEffect(() => {
    if (takeFreshSetup()) navigate("/onboarding?part=household", { replace: true });
  }, [navigate]);
  return (
    <Routes>
      <Route path="onboarding" element={<OnboardingPage />} />
      <Route element={<Layout />}>
        <Route index element={<DashboardPage />} />
        <Route path="items" element={<ItemsPage />} />
        <Route path="items/:id" element={<ItemsPage />} />
        <Route path="locations" element={<LocationsPage />} />
        <Route path="locations/:id" element={<LocationsPage />} />
        <Route path="assistant" element={<AssistantPage />} />
        <Route path="add-photo" element={<AddFromPhotoPage />} />
        <Route path="categories" element={<CategoriesPage />} />
        <Route path="tags" element={<TagsPage />} />
        <Route path="knowledge" element={<KnowledgePage />} />
        <Route path="scan" element={<ScanPage />} />
        <Route path="inventory" element={<InventoryPage />} />
        <Route path="inventory/:id" element={<InventoryPage />} />
        <Route path="capture" element={<CapturePage />} />
        <Route path="walkthrough" element={<WalkthroughPage />} />
        <Route path="walkthrough/:id" element={<WalkthroughPage />} />
        <Route path="settings" element={<SettingsPage />} />
        <Route path="*" element={<DashboardPage />} />
      </Route>
    </Routes>
  );
}
