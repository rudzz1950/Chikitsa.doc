"use client";

import React from "react";
import { AlertTriangle, CheckCircle2, History, Pill, ShoppingBag } from "lucide-react";
import { useAppState } from "@/lib/store";

export default function MedicationsPage() {
  const { activeProfile, medications, purchases, confirmPurchaseUse } = useAppState();

  const myMeds = medications.filter((m) => m.patientId === activeProfile.id);
  const activeMeds = myMeds.filter((m) => m.tier !== "stopped");
  const stoppedMeds = myMeds.filter((m) => m.tier === "stopped");
  const myPurchases = purchases.filter((p) => p.patientId === activeProfile.id);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Medications, Allergies & Pharmacy Purchases</h1>
        <p className="text-xs text-slate-500">
          Prescriptions, confirmed use, stopped medications (with reason), and retail pharmacy receipts are tracked
          separately. A receipt alone never implies consumption.
        </p>
      </div>

      {/* Confirmed Active Medications */}
      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="mb-3 flex items-center gap-2">
          <Pill className="h-4 w-4 text-teal-600" />
          <h2 className="text-sm font-semibold text-slate-900">Confirmed Active Medications ({activeMeds.length})</h2>
        </div>
        {activeMeds.length === 0 ? (
          <p className="text-xs text-slate-500">No confirmed active medications for this profile.</p>
        ) : (
          <div className="space-y-2.5">
            {activeMeds.map((m) => (
              <div key={m.id} className="rounded-lg border border-slate-200 bg-slate-50 p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <span className="text-sm font-bold text-slate-900">{m.brandName}</span>
                    <span className="ml-2 text-xs text-slate-600">{m.genericIngredients}</span>
                  </div>
                  <span className="rounded-full bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-800">
                    Confirmed Active · Started {m.startDate}
                  </span>
                </div>
                <div className="mt-1.5 text-xs text-slate-600">
                  Dose: <strong>{m.dosage}</strong> ({m.strength}) · Prescriber: {m.prescriber} · Source:{" "}
                  <span className="font-mono text-[11px]">{m.sourceRef}</span>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Historical / Stopped Medications WITH Stop Reason */}
      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <div className="mb-3 flex items-center gap-2">
          <History className="h-4 w-4 text-slate-600" />
          <h2 className="text-sm font-semibold text-slate-900">Stopped / Historical Medications ({stoppedMeds.length})</h2>
        </div>
        {stoppedMeds.length === 0 ? (
          <p className="text-xs text-slate-500">No historical stopped medications recorded.</p>
        ) : (
          <div className="space-y-2.5">
            {stoppedMeds.map((m) => (
              <div key={m.id} className="rounded-lg border border-slate-200 bg-white p-3.5">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-sm font-semibold text-slate-800">
                    {m.brandName} <span className="font-normal text-slate-500">({m.genericIngredients})</span>
                  </div>
                  <span className="rounded bg-slate-200 px-2 py-0.5 text-[11px] font-medium text-slate-700">
                    Stopped {m.startDate} → {m.endDate}
                  </span>
                </div>
                <div className="mt-1 text-xs text-slate-700">
                  <strong>Reason stopped:</strong> {m.stopReason || "Not documented"}
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Separate Pharmacy Purchases */}
      <section className="rounded-xl border border-amber-200 bg-amber-50/40 p-5">
        <div className="mb-3 flex items-center gap-2">
          <ShoppingBag className="h-4 w-4 text-amber-700" />
          <h2 className="text-sm font-semibold text-slate-900">
            Pharmacy Purchase Log (Separate from Confirmed Intake · {myPurchases.length})
          </h2>
        </div>
        {myPurchases.length === 0 ? (
          <p className="text-xs text-slate-500">No pharmacy receipts logged for this profile.</p>
        ) : (
          <div className="space-y-3">
            {myPurchases.map((p) => (
              <div key={p.id} className="rounded-lg border border-amber-200 bg-white p-4">
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div>
                    <div className="text-sm font-bold text-slate-900">
                      {p.printedName} <span className="font-normal text-slate-500">· {p.packSize}</span>
                    </div>
                    <div className="text-xs text-slate-700">{p.ingredientsSummary}</div>
                    <div className="mt-1 text-[11px] text-slate-500">
                      Purchased {p.purchasedAt} at {p.pharmacy} (Receipt {p.receiptRef}) ·{" "}
                      <strong>{p.useConfirmed ? "Use confirmed by patient" : "Reason unknown · Use unconfirmed"}</strong>
                    </div>
                  </div>
                  {p.useConfirmed ? (
                    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-100 px-2.5 py-1 text-xs font-semibold text-emerald-800">
                      <CheckCircle2 className="h-3.5 w-3.5" /> Confirmed Taken
                    </span>
                  ) : (
                    <button
                      onClick={() => confirmPurchaseUse(p.id)}
                      className="rounded-md bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-700"
                    >
                      Log First Dose (Confirm Use)
                    </button>
                  )}
                </div>
                {p.sharedIngredientWarning && (
                  <div className="mt-2.5 flex items-start gap-2 rounded-md border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-900">
                    <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-700" />
                    <span>{p.sharedIngredientWarning}</span>
                  </div>
                )}
              </div>
            ))}
          </div>
        )}
      </section>
    </div>
  );
}
