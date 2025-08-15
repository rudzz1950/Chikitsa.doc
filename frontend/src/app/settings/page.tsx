"use client";

import React, { useState } from "react";
import { CheckCircle2, KeyRound, Mail, Phone, Shield } from "lucide-react";
import { useAppState } from "@/lib/store";

export default function SettingsPage() {
  const { activeProfile, updateProfile, verifyContact } = useAppState();
  const [address, setAddress] = useState(activeProfile.address);
  const [emergencyContact, setEmergencyContact] = useState(activeProfile.emergencyContact);
  const [recoveryMsg, setRecoveryMsg] = useState("");
  const [saved, setSaved] = useState(false);

  const handleSave = (e: React.FormEvent) => {
    e.preventDefault();
    updateProfile({ address, emergencyContact });
    setSaved(true);
    setTimeout(() => setSaved(false), 2500);
  };

  return (
    <div className="max-w-3xl space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Demographics, Contacts & Account Recovery</h1>
        <p className="text-xs text-slate-500">
          Permanent Universal Patient ID (<strong>{activeProfile.id}</strong>) stays stable when phone or email changes.
        </p>
      </div>

      <form onSubmit={handleSave} className="space-y-4 rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-semibold text-slate-900">Demographic & Emergency Details</h2>
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label className="block text-xs font-medium text-slate-600">Full Name</label>
            <input
              disabled
              value={activeProfile.name}
              className="mt-1 w-full rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-600"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600">ABHA Identifier (Optional)</label>
            <input
              disabled
              value={activeProfile.abhaId || "Not linked"}
              className="mt-1 w-full rounded-md border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-600"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600">Address</label>
            <input
              value={address}
              onChange={(e) => setAddress(e.target.value)}
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
          <div>
            <label className="block text-xs font-medium text-slate-600">Emergency Contact</label>
            <input
              value={emergencyContact}
              onChange={(e) => setEmergencyContact(e.target.value)}
              className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-sm"
            />
          </div>
        </div>
        <div className="flex items-center gap-3">
          <button
            type="submit"
            className="rounded-lg bg-teal-600 px-4 py-2 text-xs font-semibold text-white hover:bg-teal-700"
          >
            Save Demographics
          </button>
          {saved && <span className="text-xs font-medium text-emerald-600">Saved to profile</span>}
        </div>
      </form>

      <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-semibold text-slate-900">Linked Contact Verification</h2>
        <div className="flex items-center justify-between rounded-lg border border-slate-200 p-3">
          <div className="flex items-center gap-2.5">
            <Phone className="h-4 w-4 text-slate-500" />
            <div>
              <div className="text-sm font-medium">{activeProfile.phone}</div>
              <div className="text-xs text-slate-500">SMS channel · Replacing requires reauthentication & notifies prior number</div>
            </div>
          </div>
          {activeProfile.phoneVerified ? (
            <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-600">
              <CheckCircle2 className="h-4 w-4" /> Verified
            </span>
          ) : (
            <button
              onClick={() => verifyContact("phone")}
              className="rounded-md bg-teal-50 px-3 py-1.5 text-xs font-semibold text-teal-800 hover:bg-teal-100"
            >
              Verify via Mock SMS
            </button>
          )}
        </div>

        <div className="flex items-center justify-between rounded-lg border border-slate-200 p-3">
          <div className="flex items-center gap-2.5">
            <Mail className="h-4 w-4 text-slate-500" />
            <div>
              <div className="text-sm font-medium">{activeProfile.email || "No email linked"}</div>
              <div className="text-xs text-slate-500">Email verification link channel</div>
            </div>
          </div>
          {activeProfile.emailVerified ? (
            <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-600">
              <CheckCircle2 className="h-4 w-4" /> Verified
            </span>
          ) : (
            <button
              onClick={() => verifyContact("email")}
              className="rounded-md bg-teal-50 px-3 py-1.5 text-xs font-semibold text-teal-800 hover:bg-teal-100"
            >
              Verify via Mock Email Link
            </button>
          )}
        </div>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="mb-2 flex items-center gap-2">
          <KeyRound className="h-4 w-4 text-slate-700" />
          <h2 className="text-sm font-semibold text-slate-900">Account Recovery & Security</h2>
        </div>
        <p className="mb-3 text-xs text-slate-500">
          Generate a single-use recovery code or initiate channel reauthentication. Previous contact channels are always
          notified on contact replacement.
        </p>
        <button
          onClick={() =>
            setRecoveryMsg("Issued single-use synthetic recovery token REC-8841-9920 (expires in 15 minutes).")
          }
          className="inline-flex items-center gap-1.5 rounded-md border border-slate-300 px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50"
        >
          <Shield className="h-3.5 w-3.5" /> Generate Mock Recovery Token
        </button>
        {recoveryMsg && (
          <div className="mt-3 rounded-md bg-amber-50 p-2.5 text-xs font-medium text-amber-900">{recoveryMsg}</div>
        )}
      </div>
    </div>
  );
}
