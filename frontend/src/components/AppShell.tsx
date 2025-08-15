"use client";

import React, { useEffect } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import {
  Activity,
  Bot,
  CalendarClock,
  FileUp,
  HeartPulse,
  LayoutDashboard,
  LogOut,
  Pill,
  Settings,
  ShieldCheck,
  Stethoscope,
} from "lucide-react";
import { useAppState } from "@/lib/store";

const PATIENT_NAV = [
  { href: "/dashboard", label: "Overview", icon: LayoutDashboard },
  { href: "/timeline", label: "25-Year Timeline", icon: CalendarClock },
  { href: "/medications", label: "Meds & Purchases", icon: Pill },
  { href: "/trends", label: "Labs & Wearables", icon: Activity },
  { href: "/symptoms", label: "Symptoms", icon: HeartPulse },
  { href: "/uploads", label: "Upload & Review", icon: FileUp },
  { href: "/assistant", label: "Cited Assistant", icon: Bot },
  { href: "/consent", label: "Consent & Access", icon: ShieldCheck },
  { href: "/settings", label: "Profile & Recovery", icon: Settings },
];

export function AppShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { session, logout, profiles, activeProfileId, setActiveProfileId, activeProfile } =
    useAppState();

  const isAuthPage = pathname === "/login";

  useEffect(() => {
    if (!session.authenticated && !isAuthPage) {
      router.replace("/login");
    }
  }, [session.authenticated, isAuthPage, router]);

  if (isAuthPage) {
    return <main className="min-h-screen bg-slate-50">{children}</main>;
  }

  if (!session.authenticated) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-slate-50 text-sm text-slate-500">
        Redirecting to sign-in...
      </div>
    );
  }

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900 md:flex-row">
      <aside className="hidden w-64 shrink-0 flex-col border-r border-slate-200 bg-white md:flex">
        <div className="border-b border-slate-200 p-4">
          <div className="flex items-center gap-2">
            <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-teal-600 font-bold text-white">
              M
            </div>
            <div>
              <div className="text-sm font-semibold text-slate-900">MedAI Memory</div>
              <div className="text-[11px] text-slate-500">Synthetic Dev · FHIR R4</div>
            </div>
          </div>
        </div>

        <div className="border-b border-slate-100 p-3">
          <label className="mb-1 block text-[11px] font-medium uppercase tracking-wide text-slate-500">
            Active Family Profile
          </label>
          <select
            aria-label="Select active family profile"
            value={activeProfileId}
            onChange={(e) => setActiveProfileId(e.target.value)}
            className="w-full rounded-md border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-xs font-medium text-slate-800 focus:border-teal-600 focus:outline-none"
          >
            {profiles.map((p) => (
              <option key={p.id} value={p.id}>
                {p.name} ({p.id})
              </option>
            ))}
          </select>
          <div className="mt-1 text-[11px] text-slate-500">
            Phone: {activeProfile?.phone || "Not set"}{" "}
            <span className={activeProfile?.phoneVerified ? "text-emerald-600" : "text-amber-600"}>
              ({activeProfile?.phoneVerified ? "Verified" : "Unverified"})
            </span>
          </div>
        </div>

        <nav className="flex-1 space-y-0.5 p-2">
          {PATIENT_NAV.map((item) => {
            const Icon = item.icon;
            const active = pathname === item.href;
            return (
              <Link
                key={item.href}
                href={item.href}
                className={`flex items-center gap-2.5 rounded-md px-3 py-2 text-xs font-medium transition ${
                  active
                    ? "bg-teal-50 text-teal-800"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
                }`}
              >
                <Icon className="h-4 w-4" />
                {item.label}
              </Link>
            );
          })}

          <div className="pt-3">
            <div className="px-3 pb-1 text-[10px] font-semibold uppercase tracking-wider text-slate-400">
              Clinician View
            </div>
            <Link
              href="/clinician"
              className={`flex items-center gap-2.5 rounded-md px-3 py-2 text-xs font-medium transition ${
                pathname === "/clinician"
                  ? "bg-indigo-50 text-indigo-800"
                  : "text-slate-600 hover:bg-slate-100 hover:text-slate-900"
              }`}
            >
              <Stethoscope className="h-4 w-4" />
              Doctor Portal
            </Link>
          </div>
        </nav>

        <div className="border-t border-slate-200 p-3">
          <button
            onClick={logout}
            className="flex w-full items-center justify-center gap-2 rounded-md border border-slate-200 px-3 py-1.5 text-xs font-medium text-slate-600 hover:bg-slate-100"
          >
            <LogOut className="h-3.5 w-3.5" />
            Sign Out
          </button>
        </div>
      </aside>

      <div className="flex flex-1 flex-col overflow-x-hidden">
        <header className="flex items-center justify-between border-b border-slate-200 bg-white px-6 py-3">
          <div className="text-xs text-slate-600">
            <span className="rounded bg-amber-100 px-2 py-0.5 font-semibold text-amber-800">
              SYNTHETIC DATA ONLY
            </span>{" "}
            Decision-support display — never autonomous diagnosis or prescribing.
          </div>
          <div className="text-xs font-medium text-slate-700">
            Profile: <span className="font-semibold text-teal-700">{activeProfile?.name || "None"}</span>
          </div>
        </header>
        <main className="flex-1 p-4 pb-20 md:p-6 md:pb-6">{children}</main>
      </div>

      {/* Mobile PWA Bottom Navigation Bar */}
      <nav
        aria-label="Mobile quick navigation"
        className="fixed inset-x-0 bottom-0 z-30 flex items-center justify-around border-t border-slate-200 bg-white px-2 py-2 md:hidden"
      >
        {[
          { href: "/dashboard", label: "Home", icon: LayoutDashboard },
          { href: "/timeline", label: "Timeline", icon: CalendarClock },
          { href: "/uploads", label: "Capture", icon: FileUp },
          { href: "/assistant", label: "AI", icon: Bot },
          { href: "/clinician", label: "Doctor", icon: Stethoscope },
        ].map((item) => {
          const Icon = item.icon;
          const active = pathname === item.href;
          return (
            <Link
              key={item.href}
              href={item.href}
              className={`flex flex-col items-center gap-0.5 rounded-md px-2 py-1 text-[10px] font-medium ${
                active ? "text-teal-700" : "text-slate-500"
              }`}
            >
              <Icon className="h-4 w-4" />
              {item.label}
            </Link>
          );
        })}
      </nav>
    </div>
  );
}
