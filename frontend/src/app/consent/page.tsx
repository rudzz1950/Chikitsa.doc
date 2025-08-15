"use client";

import React, { useState } from "react";
import { ShieldCheck, ShieldOff } from "lucide-react";
import { useAppState } from "@/lib/store";

export default function ConsentPage() {
  const { activeProfile, consents, toggleConsent, grantClinicianAccess } = useAppState();
  const [doctorLabel, setDoctorLabel] = useState("Dr. Ananya Rao (Pulmonology · KMC-55102)");
  const [purpose, setPurpose] = useState("Second opinion consultation for persistent dry cough");

  const myGrants = consents.filter((g) => g.patientId === activeProfile.id);

  const handleGrant = (e: React.FormEvent) => {
    e.preventDefault();
    if (!doctorLabel.trim()) return;
    grantClinicianAccess(doctorLabel.trim(), purpose.trim());
  };

  return (
    <div className="max-w-3xl space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Consent History, Approval & Immediate Revocation</h1>
        <p className="text-xs text-slate-500">
          Revoking a clinician grant immediately blocks all subsequent reads, briefs, and document views in the Doctor
          Portal.
        </p>
      </div>

      <form onSubmit={handleGrant} className="space-y-3 rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-semibold text-slate-900">Approve New Time-Limited Clinician Grant</h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <input
            value={doctorLabel}
            onChange={(e) => setDoctorLabel(e.target.value)}
            className="rounded-md border border-slate-300 px-3 py-2 text-xs"
          />
          <input
            value={purpose}
            onChange={(e) => setPurpose(e.target.value)}
            className="rounded-md border border-slate-300 px-3 py-2 text-xs"
          />
        </div>
        <button
          type="submit"
          className="rounded-lg bg-teal-600 px-4 py-2 text-xs font-semibold text-white hover:bg-teal-700"
        >
          Approve Scoped 14-Day Grant
        </button>
      </form>

      <div className="space-y-3">
        {myGrants.map((g) => (
          <div key={g.id} className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-start justify-between gap-3">
              <div>
                <div className="flex items-center gap-2">
                  {g.status === "active" ? (
                    <ShieldCheck className="h-4 w-4 text-emerald-600" />
                  ) : (
                    <ShieldOff className="h-4 w-4 text-rose-600" />
                  )}
                  <span className="text-sm font-bold text-slate-900">{g.granteeName}</span>
                  <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] uppercase text-slate-600">
                    {g.granteeRole}
                  </span>
                </div>
                <p className="mt-1 text-xs text-slate-600">{g.purpose}</p>
                <div className="mt-1.5 flex flex-wrap gap-1">
                  {g.scope.map((s) => (
                    <span key={s} className="rounded bg-teal-50 px-1.5 py-0.5 font-mono text-[10px] text-teal-800">
                      {s}
                    </span>
                  ))}
                </div>
                <div className="mt-1 text-[11px] text-slate-400">
                  Granted: {g.grantedAt} · Expires: {g.expiresAt} · ID: {g.id}
                </div>
              </div>
              <button
                onClick={() => toggleConsent(g.id)}
                className={`rounded-md px-3 py-1.5 text-xs font-semibold ${
                  g.status === "active"
                    ? "bg-rose-600 text-white hover:bg-rose-700"
                    : "bg-emerald-600 text-white hover:bg-emerald-700"
                }`}
              >
                {g.status === "active" ? "Revoke Immediately" : "Restore Grant"}
              </button>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
