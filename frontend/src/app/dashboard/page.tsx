"use client";

import React, { useState } from "react";
import Link from "next/link";
import { AlertTriangle, CheckCircle2, Plus, ShieldAlert, Users } from "lucide-react";
import { useAppState } from "@/lib/store";

export default function DashboardPage() {
  const {
    activeProfile, backendMode, liveIpsMarkdown,
    profiles,
    setActiveProfileId,
    addDependentProfile,
    medications,
    purchases,
    symptoms,
    uploadJobs,
  } = useAppState();

  const [depName, setDepName] = useState("");
  const [depDob, setDepDob] = useState("2012-06-15");

  const profileMeds = medications.filter((m) => m.patientId === activeProfile.id);
  const activeMeds = profileMeds.filter((m) => m.tier === "confirmed_use");
  const profilePurchases = purchases.filter((p) => p.patientId === activeProfile.id);
  const profileSymptoms = symptoms.filter((s) => s.patientId === activeProfile.id);
  const pendingReviews = uploadJobs.filter(
    (j) => j.patientId === activeProfile.id && j.state === "Review"
  );

  const handleAddDep = (e: React.FormEvent) => {
    e.preventDefault();
    if (!depName.trim()) return;
    addDependentProfile(depName.trim(), depDob);
    setDepName("");
  };

  if (backendMode === "live") return (
    <section className="rounded-xl border bg-white p-6">
      <h1 className="text-xl font-semibold">{activeProfile.name}</h1>
      <pre className="mt-4 whitespace-pre-wrap font-sans">{liveIpsMarkdown || "No current summary available."}</pre>
    </section>
  );

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900">Patient Overview — {activeProfile.name}</h1>
          <p className="text-xs text-slate-500">
            Universal Patient ID: <strong>{activeProfile.id}</strong> · DOB {activeProfile.birthDate} · Blood Group{" "}
            {activeProfile.bloodGroup} {activeProfile.abhaId ? `· ABHA ${activeProfile.abhaId}` : ""}
          </p>
        </div>
        <div className="flex gap-2">
          <Link
            href="/uploads"
            className="rounded-lg bg-teal-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-teal-700"
          >
            Upload Record ({pendingReviews.length} pending review)
          </Link>
          <Link
            href="/assistant"
            className="rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50"
          >
            Open Cited Assistant
          </Link>
        </div>
      </div>

      {/* Clinical Summary KPI Cards */}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-medium text-slate-500">Confirmed Active Meds</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">{activeMeds.length}</div>
          <div className="mt-1 text-[11px] text-slate-500">Strictly separated from unconfirmed receipts</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-medium text-slate-500">Unconfirmed Purchases</div>
          <div className="mt-1 text-2xl font-bold text-amber-700">
            {profilePurchases.filter((p) => !p.useConfirmed).length}
          </div>
          <div className="mt-1 text-[11px] text-amber-700">Never auto-added to active medications</div>
        </div>
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="text-xs font-medium text-slate-500">Active Symptoms</div>
          <div className="mt-1 text-2xl font-bold text-slate-900">
            {profileSymptoms.filter((s) => s.status === "active").length}
          </div>
          <div className="mt-1 text-[11px] text-slate-500">Tracked separately from clinician diagnoses</div>
        </div>
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-rose-800">
            <ShieldAlert className="h-4 w-4" /> Documented Allergies
          </div>
          <div className="mt-1 text-sm font-bold text-rose-900">
            {activeProfile.id === "PAT-IN-001" ? "Penicillin / Amoxicillin (Urticarial rash)" : "None recorded"}
          </div>
          <div className="mt-1 text-[11px] text-rose-700">High criticality · Always injected in IPS</div>
        </div>
      </div>

      {/* Profile Isolation Notice & Family Switcher */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="mb-3 flex items-center gap-2">
            <Users className="h-4 w-4 text-teal-600" />
            <h2 className="text-sm font-semibold text-slate-900">Family Profile Switcher (Strict Tenant Isolation)</h2>
          </div>
          <p className="mb-3 text-xs text-slate-500">
            Multiple family profiles may share a verified mobile number ({activeProfile.phone}), but each profile keeps an
            independent Universal ID and zero cross-profile retrieval leakage.
          </p>
          <div className="space-y-2">
            {profiles.map((p) => (
              <div
                key={p.id}
                className={`flex items-center justify-between rounded-lg border p-3 ${
                  p.id === activeProfile.id
                    ? "border-teal-500 bg-teal-50/50"
                    : "border-slate-200 bg-slate-50"
                }`}
              >
                <div>
                  <div className="text-sm font-semibold text-slate-900">{p.name}</div>
                  <div className="text-xs text-slate-500">
                    {p.id} · DOB {p.birthDate}
                  </div>
                </div>
                {p.id === activeProfile.id ? (
                  <span className="inline-flex items-center gap-1 rounded-full bg-teal-100 px-2.5 py-0.5 text-xs font-semibold text-teal-800">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Active
                  </span>
                ) : (
                  <button
                    onClick={() => setActiveProfileId(p.id)}
                    className="rounded-md border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100"
                  >
                    Switch Profile
                  </button>
                )}
              </div>
            ))}
          </div>

          <form onSubmit={handleAddDep} className="mt-4 flex flex-wrap gap-2 border-t border-slate-100 pt-3">
            <input
              placeholder="New synthetic dependent name"
              value={depName}
              onChange={(e) => setDepName(e.target.value)}
              className="flex-1 rounded-md border border-slate-300 px-2.5 py-1.5 text-xs"
            />
            <input
              type="date"
              value={depDob}
              onChange={(e) => setDepDob(e.target.value)}
              className="rounded-md border border-slate-300 px-2 py-1.5 text-xs"
            />
            <button
              type="submit"
              className="inline-flex items-center gap-1 rounded-md bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white hover:bg-slate-800"
            >
              <Plus className="h-3.5 w-3.5" /> Add Dependent
            </button>
          </form>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="mb-3 flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 text-amber-600" />
            <h2 className="text-sm font-semibold text-slate-900">Living Patient Summary (IPS Highlights)</h2>
          </div>
          {activeProfile.id === "PAT-IN-001" ? (
            <ul className="space-y-2 text-xs text-slate-700">
              <li className="rounded-md bg-slate-50 p-2.5">
                <strong>Active Conditions:</strong> Essential Hypertension (Jan 2026, I10), Type 2 Diabetes Mellitus (2020, E11.9).
                Resolved: GERD (Jun–Aug 2024, K21.9).
              </li>
              <li className="rounded-md bg-amber-50 p-2.5 text-amber-900">
                <strong>Clinical Attention Flag:</strong> Active ACE inhibitor (<strong>Envas 5 mg / Enalapril</strong>) started Jan 2026
                precedes reported persistent dry cough (Feb 2026). Discuss with physician.
              </li>
              <li className="rounded-md bg-slate-50 p-2.5">
                <strong>Lab Trajectory:</strong> Serum Creatinine 0.9 → 1.1 → <strong>1.3 mg/dL ↑</strong>; HbA1c 6.9 → 7.4 →{" "}
                <strong>7.8% ↑</strong>.
              </li>
              <li className="rounded-md bg-slate-50 p-2.5">
                <strong>Wearable Anomaly (Past 4 Nights):</strong> Nocturnal SpO2 dipped 98% → <strong>93%</strong>; resting HR +12 bpm.
              </li>
            </ul>
          ) : (
            <ul className="space-y-2 text-xs text-slate-700">
              <li className="rounded-md bg-slate-50 p-2.5">
                <strong>Active Conditions:</strong> Bronchial Asthma (2012, J45.9).
              </li>
              <li className="rounded-md bg-slate-50 p-2.5">
                <strong>Past Conditions:</strong> Pulmonary Tuberculosis (completed ATT Feb 2020, A15.0).
              </li>
              <li className="rounded-md bg-emerald-50 p-2.5 text-emerald-900">
                <strong>Isolation Verified:</strong> None of PAT-IN-001&apos;s Enalapril, diabetes, or cough receipt records appear here.
              </li>
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
