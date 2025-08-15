"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { ShieldCheck, Stethoscope, UserPlus } from "lucide-react";
import { DEMO, useAppState } from "@/lib/store";

export default function LoginPage() {
  const router = useRouter();
  const { loginAsPatient, loginAsClinician } = useAppState();
  const [error, setError] = useState("");
  const [mode, setMode] = useState<"patient" | "clinician">("patient");
  const [name, setName] = useState(DEMO ? "Aarav Mehta" : "");
  const [phone, setPhone] = useState(DEMO ? "+919876543210" : "");
  const [email, setEmail] = useState(DEMO ? "aarav.mehta@example.in" : "");
  const [otpSent, setOtpSent] = useState(false);
  const [otpCode, setOtpCode] = useState("");
  const [doctorName, setDoctorName] = useState("Dr. Rajesh Sharma");
  const [regId, setRegId] = useState("KMC-48219");

  const handlePatientSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    try { await loginAsPatient(name, phone, email); }
    catch { setError("Registration unavailable. Check your details and connection."); return; }
    router.push("/dashboard");
  };

  const handleClinicianSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    loginAsClinician(doctorName, regId);
    router.push("/clinician");
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-gradient-to-br from-slate-50 to-teal-50 p-6">
      <div className="w-full max-w-md rounded-2xl border border-slate-200 bg-white p-6 shadow-sm">
        <div className="mb-4 flex items-center gap-2">
          <ShieldCheck className="h-6 w-6 text-teal-600" />
          <div>
            <h1 className="text-lg font-bold text-slate-900">MedAI Contextual Memory</h1>
            <p className="text-xs text-slate-500">Synthetic Dev · Registration, Verification & Sign-In</p>
          </div>
        </div>

        <div className="mb-5 grid grid-cols-2 gap-2 rounded-lg bg-slate-100 p-1">
          <button
            type="button"
            onClick={() => setMode("patient")}
            className={`flex items-center justify-center gap-1.5 rounded-md py-1.5 text-xs font-semibold ${
              mode === "patient" ? "bg-white text-teal-700 shadow-xs" : "text-slate-600"
            }`}
          >
            <UserPlus className="h-3.5 w-3.5" /> Patient / Family
          </button>
          <button
            type="button"
            disabled={!DEMO} onClick={() => setMode("clinician")}
            className={`flex items-center justify-center gap-1.5 rounded-md py-1.5 text-xs font-semibold ${
              mode === "clinician" ? "bg-white text-indigo-700 shadow-xs" : "text-slate-600"
            }`}
          >
            <Stethoscope className="h-3.5 w-3.5" /> Clinician Portal
          </button>
        </div>

        {mode === "patient" ? (
          <form onSubmit={handlePatientSubmit} className="space-y-3">
            {error && <p role="alert">{error}</p>}
            <div>
              <label className="block text-xs font-medium text-slate-700">Full Name</label>
              <input
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Mobile Phone (E.164)</label>
              <div className="mt-1 flex gap-2">
                <input
                  value={phone}
                  onChange={(e) => setPhone(e.target.value)}
                  className="flex-1 rounded-md border border-slate-300 px-3 py-2 text-sm"
                />
                <button
                  type="button"
                  hidden={!DEMO} onClick={() => setOtpSent(true)}
                  className="rounded-md bg-slate-100 px-3 text-xs font-medium text-slate-700 hover:bg-slate-200"
                >
                  Send Mock OTP
                </button>
              </div>
            </div>
            {otpSent && (
              <div className="rounded-md border border-teal-200 bg-teal-50 p-2.5 text-xs text-teal-800">
                Mock SMS challenge issued (demo code: <strong>482910</strong>). Shared family numbers never auto-merge profiles.
                <input
                  placeholder="Enter 6-digit OTP"
                  value={otpCode}
                  onChange={(e) => setOtpCode(e.target.value)}
                  className="mt-1.5 w-full rounded border border-teal-300 bg-white px-2 py-1 text-xs"
                />
              </div>
            )}
            <div>
              <label className="block text-xs font-medium text-slate-700">Email Address</label>
              <input
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <button
              type="submit"
              className="w-full rounded-lg bg-teal-600 py-2.5 text-sm font-semibold text-white hover:bg-teal-700"
            >
              Continue to Patient Dashboard
            </button>
          </form>
        ) : (
          <form onSubmit={handleClinicianSubmit} className="space-y-3">
            <div>
              <label className="block text-xs font-medium text-slate-700">Clinician Name</label>
              <input
                value={doctorName}
                onChange={(e) => setDoctorName(e.target.value)}
                required
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <div>
              <label className="block text-xs font-medium text-slate-700">Medical Registration ID (NMC / SMC)</label>
              <input
                value={regId}
                onChange={(e) => setRegId(e.target.value)}
                required
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
              />
            </div>
            <p className="rounded-md bg-indigo-50 p-2.5 text-xs text-indigo-800">
              Clinicians can view ONLY patient records backed by an active, non-revoked consent grant.
            </p>
            <button
              type="submit"
              className="w-full rounded-lg bg-indigo-600 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
            >
              Sign In to Clinician Portal
            </button>
          </form>
        )}
      </div>
    </div>
  );
}
