import { lazy, Suspense, useEffect, useState } from "react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { Activity, Bell, Bot, FolderKanban, LayoutDashboard, Menu, Moon, Settings, Sun } from "lucide-react";
import { CaseProvider } from "./cases";
import { Spinner, ToastProvider } from "./components/ui";
import { HubProvider, useHub } from "./state";
import Monitor from "./pages/Monitor";
import Alarms from "./pages/Alarms";

const Dashboards = lazy(() => import("./pages/Dashboards"));
const Assistant = lazy(() => import("./pages/Assistant"));
const Cases = lazy(() => import("./pages/Cases"));
const Setup = lazy(() => import("./pages/Setup"));

const NAV = [
  { to: "/", label: "Monitor", icon: Activity, end: true },
  { to: "/alarms", label: "Alarms", icon: Bell },
  { to: "/dashboards", label: "Dashboards", icon: LayoutDashboard },
  { to: "/assistant", label: "AI assistant", short: "Assistant", icon: Bot },
  { to: "/cases", label: "Cases", icon: FolderKanban },
  { to: "/setup", label: "Setup", icon: Settings },
];

function useTheme() {
  const [theme, setTheme] = useState<string | null>(() => localStorage.getItem("hub.theme"));
  useEffect(() => {
    if (theme) document.documentElement.dataset.theme = theme;
    else delete document.documentElement.dataset.theme;
  }, [theme]);
  // Light is the brand's default face; dark is an opt-in for screens that need it.
  const dark = theme === "dark";
  return { dark, toggle: () => { const t = dark ? "light" : "dark"; localStorage.setItem("hub.theme", t); setTheme(t); } };
}

function Shell() {
  const { priority, config, newAlarms } = useHub();
  const { dark, toggle } = useTheme();
  const [more, setMore] = useState(false);
  const loc = useLocation();
  useEffect(() => setMore(false), [loc.pathname]);
  const critical = priority?.counts.critical || 0;
  const badge = (to: string) =>
    to === "/" && critical ? <span className="count" title="Critical issues">{critical}</span>
      : to === "/alarms" && newAlarms ? <span className="count" title="New alarms">{newAlarms}</span> : null;

  return (
    <div className="shell">
      <nav className="sidenav" aria-label="Main">
        <div className="brand">
          <img className="badge-logo" src="/logo-badge.svg" alt="" />
          <div className="wordmark">Elevate Living<span className="descriptor">Network monitoring</span></div>
        </div>
        {NAV.map(({ to, label, icon: Icon, end }) => (
          <NavLink key={to} to={to} end={end} className="navlink"><Icon aria-hidden />{label}{badge(to)}</NavLink>
        ))}
        <div className="nav-foot">
          <span>{config ? `v${config.version}` : ""}</span>
          <button className="btn ghost sm icon" onClick={toggle} aria-label={dark ? "Use light theme" : "Use dark theme"}>
            {dark ? <Sun /> : <Moon />}
          </button>
        </div>
      </nav>

      <header className="mobile-top no-print">
        <img className="badge-logo" src="/logo-badge.svg" alt="" />
        <div className="wordmark">Elevate Living<span className="descriptor">Network monitoring</span></div>
      </header>

      <main className="main">
        <Suspense fallback={<Spinner />}>
          <Routes>
            <Route path="/" element={<Monitor />} />
            <Route path="/alarms" element={<Alarms />} />
            <Route path="/dashboards" element={<Dashboards />} />
            <Route path="/dashboards/:id" element={<Dashboards />} />
            <Route path="/assistant" element={<Assistant />} />
            <Route path="/cases" element={<Cases />} />
            <Route path="/setup" element={<Setup />} />
            <Route path="*" element={<Monitor />} />
          </Routes>
        </Suspense>
      </main>

      <nav className="tabbar no-print" aria-label="Main">
        {NAV.slice(0, 4).map(({ to, label, short, icon: Icon, end }) => (
          <NavLink key={to} to={to} end={end}>
            <Icon aria-hidden />{short || label}
            {((to === "/" && critical) || (to === "/alarms" && newAlarms)) ? <span className="dot" /> : null}
          </NavLink>
        ))}
        <button type="button" onClick={() => setMore((m) => !m)} aria-expanded={more}
          className={["/cases", "/setup"].includes(loc.pathname) ? "active" : ""}>
          <Menu aria-hidden />More
        </button>
      </nav>
      {more && (
        <div className="more-sheet no-print">
          {NAV.slice(4).map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} className="navlink"><Icon aria-hidden />{label}</NavLink>
          ))}
          <button className="navlink btn ghost" style={{ width: "100%", justifyContent: "flex-start" }} onClick={toggle}>
            {dark ? <Sun aria-hidden /> : <Moon aria-hidden />}{dark ? "Light theme" : "Dark theme"}
          </button>
        </div>
      )}
    </div>
  );
}

export default function App() {
  return (
    <ToastProvider>
      <HubProvider>
        <CaseProvider>
          <Shell />
        </CaseProvider>
      </HubProvider>
    </ToastProvider>
  );
}
