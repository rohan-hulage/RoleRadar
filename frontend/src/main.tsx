import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter, NavLink, Outlet, Route, Routes } from "react-router";
import "./index.css";
import { Activity } from "./pages/Activity";
import { Applications } from "./pages/Applications";
import { FormWindow } from "./pages/FormWindow";
import { JobDetails } from "./pages/JobDetails";
import { Jobs } from "./pages/Jobs";
import { Settings } from "./pages/Settings";
import { Page } from "./ui";

const LINKS = [
  ["/", "Jobs"],
  ["/applications", "Applied"],
  ["/activity", "Activity"],
  ["/settings", "Settings"],
] as const;

function Layout() {
  return (
    <div className="min-h-dvh md:grid md:grid-cols-[13rem_1fr]">
      <nav
        aria-label="Main"
        className="border-line bg-surface max-md:border-b md:sticky md:top-0 md:h-dvh md:border-r md:px-3 md:py-8"
      >
        <p className="px-4 pt-4 font-semibold md:px-3 md:pt-0 md:pb-5">RoleRadar</p>
        <ul className="flex overflow-x-auto px-2 py-2 md:flex-col md:gap-1 md:px-0">
          {LINKS.map(([to, label]) => (
            <li key={to}>
              <NavLink
                to={to}
                end={to === "/"}
                className={({ isActive }) =>
                  `block rounded-md px-3 py-2 text-sm ${isActive ? "bg-page font-semibold text-ink" : "text-muted hover:text-ink"}`
                }
              >
                {label}
              </NavLink>
            </li>
          ))}
        </ul>
      </nav>
      <Outlet />
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <BrowserRouter>
      <Routes>
        <Route path="form/:id" element={<FormWindow />} />
        <Route element={<Layout />}>
          <Route index element={<Jobs />} />
          <Route path="jobs/:id" element={<JobDetails />} />
          <Route path="applications" element={<Applications />} />
          <Route path="activity/:id?" element={<Activity />} />
          <Route path="settings" element={<Settings />} />
          <Route path="*" element={<Page title="Page not found">Use the menu to find your way back.</Page>} />
        </Route>
      </Routes>
    </BrowserRouter>
  </StrictMode>,
);
