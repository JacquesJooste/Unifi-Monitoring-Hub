import { lazy, Suspense, useEffect, useState } from "react";
import { NavLink, Route, Routes, useLocation } from "react-router-dom";
import { Activity, Bell, Bot, FolderKanban, KeyRound, LayoutDashboard, LogOut, Menu, Moon, Settings, ShieldCheck, Sun } from "lucide-react";
import { AuthGate, useAuth } from "./auth";
import { CaseProvider } from "./cases";
import { Spinner, ToastProvider } from "./components/ui";
import { PasswordSheet } from "./components/PasswordSheet";
import type { Permission } from "./types";
import { HubProvider, useHub } from "./state";
import Monitor from "./pages/Monitor";
import Alarms from "./pages/Alarms";

const Dashboards = lazy(() => import("./pages/Dashboards"));
const Assistant = lazy(() => import("./pages/Assistant"));
const Cases = lazy(() => import("./pages/Cases"));
const Setup = lazy(() => import("./pages/Setup"));
const Admin = lazy(() => import("./pages/Admin"));

const NAV: { to: string; label: string; short?: string; icon: typeof Activity; end?: boolean; needs?: Permission }[] = [
  { to: "/", label: "Monitor", icon: Activity, end: true },
  { to: "/alarms", label: "Alarms", icon: Bell },
  { to: "/dashboards", label: "Dashboards", icon: LayoutDashboard },
  { to: "/assistant", label: "AI assistant", short: "Assistant", icon: Bot },
  { to: "/cases", label: "Cases", icon: FolderKanban },
  { to: "/setup", label: "Setup", icon: Settings, needs: "configure" },
  { to: "/admin", label: "Administration", icon: ShieldCheck, needs: "admin" },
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
  const { user, can, signOut } = useAuth();
  const { dark, toggle } = useTheme();
  const [more, setMore] = useState(false);
  const [pw, setPw] = useState(false);
  const nav = NAV.filter((n) => !n.needs || can(n.needs));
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
        {nav.map(({ to, label, icon: Icon, end }) => (
          <NavLink key={to} to={to} end={end} className="navlink"><Icon aria-hidden />{label}{badge(to)}</NavLink>
        ))}
        <div className="nav-user">
          <div className="who"><b>{user.display_name}</b><span>{user.role}</span></div>
          <button className="btn ghost sm icon" onClick={() => setPw(true)} aria-label="Change your password" title="Change your password"><KeyRound /></button>
          <button className="btn ghost sm icon" onClick={signOut} aria-label="Sign out" title="Sign out"><LogOut /></button>
        </div>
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
            <Route path="/dashboards/grafana/:uid" element={<Dashboards />} />
            <Route path="/assistant" element={<Assistant />} />
            <Route path="/cases" element={<Cases />} />
            {can("configure") && <Route path="/setup" element={<Setup />} />}
            {can("admin") && <Route path="/admin" element={<Admin />} />}
            <Route path="*" element={<Monitor />} />
          </Routes>
        </Suspense>
      </main>

      <nav className="tabbar no-print" aria-label="Main">
        {nav.slice(0, 4).map(({ to, label, short, icon: Icon, end }) => (
          <NavLink key={to} to={to} end={end}>
            <Icon aria-hidden />{short || label}
            {((to === "/" && critical) || (to === "/alarms" && newAlarms)) ? <span className="dot" /> : null}
          </NavLink>
        ))}
        <button type="button" onClick={() => setMore((m) => !m)} aria-expanded={more}
          className={["/cases", "/setup", "/admin"].includes(loc.pathname) ? "active" : ""}>
          <Menu aria-hidden />More
        </button>
      </nav>
      {more && (
        <div className="more-sheet no-print">
          {nav.slice(4).map(({ to, label, icon: Icon }) => (
            <NavLink key={to} to={to} className="navlink"><Icon aria-hidden />{label}</NavLink>
          ))}
          <div className="muted xs" style={{ padding: "8px 12px 0" }}>Signed in as {user.display_name} · {user.role}</div>
          <button className="navlink btn ghost" style={{ width: "100%", justifyContent: "flex-start" }} onClick={() => setPw(true)}>
            <KeyRound aria-hidden />Change password
          </button>
          <button className="navlink btn ghost" style={{ width: "100%", justifyContent: "flex-start" }} onClick={signOut}>
            <LogOut aria-hidden />Sign out
          </button>
          <button className="navlink btn ghost" style={{ width: "100%", justifyContent: "flex-start" }} onClick={toggle}>
            {dark ? <Sun aria-hidden /> : <Moon aria-hidden />}{dark ? "Light theme" : "Dark theme"}
          </button>
        </div>
      )}
      <PasswordSheet open={pw} onClose={() => setPw(false)} />
    </div>
  );
}

export default function App() {
  return (
    <ToastProvider>
      <AuthGate>
        <HubProvider>
          <CaseProvider>
            <Shell />
          </CaseProvider>
        </HubProvider>
      </AuthGate>
    </ToastProvider>
  );
}
