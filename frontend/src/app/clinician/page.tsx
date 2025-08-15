"use client";

import React, { useEffect, useRef, useState } from "react";
import Link from "next/link";
import { AlertTriangle, FileCheck2, Lock, Stethoscope } from "lucide-react";
import { TrendChart } from "@/components/TrendChart";
import { LAB_SERIES } from "@/lib/mockData";
import { API_BASE, DEMO, useAppState } from "@/lib/store";

interface LiveSafetyFinding {
  finding_type?: string;
  interaction_type?: string;
  severity?: string;
  summary?: string;
  ingredient_inn?: string;
  brands?: string[];
  message?: string;
}

export default function ClinicianPortalPage() {
  const {
    activeProfile,
    session,
    backendMode,
    liveIpsMarkdown,
    consents,
    medications,
    purchases,
    timeline,
    correctionsLog,
    addClinicianCorrection,
  } = useAppState();

  const [correctionNote, setCorrectionNote] = useState("");
  const [inspectedSource, setInspectedSource] = useState<string | null>(null);
  const [liveSafetyBanner, setLiveSafetyBanner] = useState<string | null>(null);
  const [liveSafetyAlerts, setLiveSafetyAlerts] = useState<LiveSafetyFinding[]>([]);
  const [missingInputs, setMissingInputs] = useState<string[]>([]);
  const [checkingSafety, setCheckingSafety] = useState(false);
  const abortRef = useRef<AbortController | null>(null);
  const profileRef = useRef<string>(activeProfile?.id || "");

  useEffect(() => {
    const nextId = activeProfile?.id || "";
    if (profileRef.current !== nextId) {
      abortRef.current?.abort();
      profileRef.current = nextId;
      setLiveSafetyBanner(null);
      setLiveSafetyAlerts([]);
      setMissingInputs([]);
      setInspectedSource(null);
    }
    return () => {
      abortRef.current?.abort();
    };
  }, [activeProfile?.id]);

  if (!activeProfile) {
    return (
      <div className="mx-auto max-w-xl rounded-2xl border border-slate-200 bg-white p-6 text-center text-xs text-slate-600">
        No authorized patient profile selected. Sign in to the live API with an active consent grant.
      </div>
    );
  }

  const activeClinicianGrant = consents.find(
    (g) =>
      g.patientId === activeProfile.id &&
      g.granteeRole === "clinician" &&
      g.status === "active"
  );

  // Strict consent enforcement: revoked grant immediately denies clinician access!
  if (!activeClinicianGrant) {
    return (
      <div className="mx-auto max-w-xl rounded-2xl border border-rose-200 bg-rose-50 p-6 text-center">
        <Lock className="mx-auto h-8 w-8 text-rose-600" />
        <h1 className="mt-3 text-lg font-bold text-rose-950">Clinician Access Denied — No Active Consent Grant</h1>
        <p className="mt-2 text-xs text-rose-800">
          Patient <strong>{activeProfile.name}</strong> ({activeProfile.id}) has no active clinician grant (or the
          grant was revoked). All records, timelines, briefs, and source files are blocked.
        </p>
        <Link
          href="/consent"
          className="mt-4 inline-block rounded-lg bg-rose-700 px-4 py-2 text-xs font-semibold text-white hover:bg-rose-800"
        >
          Manage Patient Consent Grants
        </Link>
      </div>
    );
  }

  const myMeds = medications.filter((m) => m.patientId === activeProfile.id);
  const myPurchases = purchases.filter((p) => p.patientId === activeProfile.id);
  const myTimeline = timeline.filter((t) => t.patientId === activeProfile.id);

  const handleCorrection = (e: React.FormEvent) => {
    e.preventDefault();
    if (!correctionNote.trim()) return;
    addClinicianCorrection(correctionNote.trim());
    setCorrectionNote("");
  };

  const runLiveSafetyCheck = async () => {
    const requestedProfileId = activeProfile.id;
    abortRef.current?.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setCheckingSafety(true);
    setLiveSafetyBanner(null);
    setMissingInputs([]);

    // A20: Bind safety checks to server-side reviewed patient records instead of hardcoded demo values
    const body = {
      active_medications: [],
      include_patient_records: true,
    };

    try {
      let res: Response | null = null;
      if (backendMode === "live" && session.accessToken) {
        res = await fetch(`${API_BASE}/v1/patients/${requestedProfileId}/safety-check`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${session.accessToken}`,
          },
          body: JSON.stringify(body),
          signal: ctrl.signal,
        });
      }
      if (profileRef.current !== requestedProfileId) return;
      if (res && res.ok) {
        const data = (await res.json()) as {
          duplicate_alerts?: LiveSafetyFinding[];
          clinical_interactions?: LiveSafetyFinding[];
          missing_inputs?: string[];
        };
        if (profileRef.current !== requestedProfileId) return;
        const combined = [...(data.duplicate_alerts || []), ...(data.clinical_interactions || [])];
        setLiveSafetyAlerts(combined);
        setMissingInputs(data.missing_inputs || []);
        setLiveSafetyBanner(
          `Live Pharmacy & Renal Safety Check completed (${combined.length} alert(s) returned).`
        );
      } else {
        setLiveSafetyBanner("Safety check unavailable. Verify authenticated API connection.");
      }
    } catch {
      if (ctrl.signal.aborted || profileRef.current !== requestedProfileId) return;
      setLiveSafetyBanner("Safety check unavailable. Verify authenticated API connection.");
    } finally {
      if (profileRef.current === requestedProfileId) setCheckingSafety(false);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-indigo-200 bg-indigo-50 p-4">
        <div className="flex items-center gap-2.5">
          <Stethoscope className="h-5 w-5 text-indigo-700" />
          <div>
            <h1 className="text-base font-bold text-indigo-950">
              Clinician Consultation Brief — {activeProfile.name} ({activeProfile.id})
            </h1>
            <p className="text-xs text-indigo-800">
              Authorized via Grant <strong>{activeClinicianGrant.id}</strong> · Scope:{" "}
              {activeClinicianGrant.scope.join(", ")} · Expires {activeClinicianGrant.expiresAt}
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            type="button"
            onClick={runLiveSafetyCheck}
            disabled={checkingSafety}
            className="rounded-md bg-indigo-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {checkingSafety ? "Checking..." : "Run Live Safety Check"}
          </button>
          <Link
            href="/consent"
            className="rounded-md border border-indigo-300 bg-white px-3 py-1.5 text-xs font-semibold text-indigo-800 hover:bg-indigo-100"
          >
            Test Consent Revocation
          </Link>
        </div>
      </div>

      {liveSafetyBanner && (
        <div className="rounded-xl border border-indigo-200 bg-white p-4 text-xs text-slate-800">
          <div className="font-semibold text-indigo-900">{liveSafetyBanner}</div>
          {missingInputs.length > 0 && (
            <div className="mt-1.5 text-[11px] text-amber-800">
              Missing reviewed inputs: {missingInputs.join(", ")}
            </div>
          )}
          {liveSafetyAlerts.length > 0 && (
            <ul className="mt-2 list-disc space-y-1 pl-5 text-slate-700">
              {liveSafetyAlerts.map((a, i) => (
                <li key={i}>
                  <strong>{(a.severity || a.interaction_type || a.finding_type || "ALERT").toUpperCase()}:</strong>{" "}
                  {a.summary || a.message || `${a.ingredient_inn} (${(a.brands || []).join(", ")})`}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {/* Cited Pre-Visit Consultation Brief */}
      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="mb-3 text-sm font-bold text-slate-900">
          Cited Pre-Visit Brief (Assistive Decision Support Only)
        </h2>
        {!DEMO ? (
          liveIpsMarkdown ? (
            <pre className="whitespace-pre-wrap rounded-lg border border-slate-200 bg-slate-50 p-3 font-mono text-xs text-slate-800">
              {liveIpsMarkdown}
            </pre>
          ) : (
            <p className="text-xs text-slate-500">
              No live IPS summary loaded for {activeProfile.name}. Refresh from the authenticated API to view verified records.
            </p>
          )
        ) : (
          <div className="space-y-2.5 text-xs text-slate-800">
            <div className="rounded-lg border border-amber-200 bg-amber-50 p-3">
              <strong>Primary Medication–Symptom Correlation:</strong> Patient logged persistent dry cough (onset
              2026-02-12) ~4 weeks after starting <strong>Envas 5 mg (Enalapril, ACE inhibitor)</strong> on 2026-01-13.{" "}
              <button
                onClick={() => setInspectedSource("MEDSTMT-P1-ENVAS · 2026-01-13 · Apollo Hospitals · Enalapril 5 mg OD")}
                className="font-mono text-[11px] font-semibold text-indigo-700 underline"
              >
                [cite: MEDSTMT-P1-ENVAS]
              </button>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <strong>Relevant Past Conditions & Baseline Imaging:</strong> Resolved GERD (Jun–Aug 2024, stopped Pan-D
              after resolution) and Normal Baseline Chest X-Ray (2025-08-20).{" "}
              <button
                onClick={() => setInspectedSource("DIAG-P1-CXR-2025-08 · 2025-08-20 · Metro Diagnostics · Bilateral lung fields clear")}
                className="font-mono text-[11px] font-semibold text-indigo-700 underline"
              >
                [cite: DIAG-P1-CXR-2025-08]
              </button>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-3">
              <strong>Physiological & Lab Red Flags:</strong> Creatinine trending 0.9 → 1.1 → 1.3 mg/dL (eGFR 61);
              wearable nocturnal SpO2 dipped 98% → 93% with resting HR +12 bpm over 4 nights.{" "}
              <button
                onClick={() => setInspectedSource("OBS-P1-CREAT-2025B · 2025-11-02 · Serum Creatinine 1.3 mg/dL (Ref 0.7-1.2)")}
                className="font-mono text-[11px] font-semibold text-indigo-700 underline"
              >
                [cite: OBS-P1-CREAT-2025B]
              </button>
            </div>
          </div>
        )}
        {inspectedSource && (
          <div className="mt-3 rounded-md border border-indigo-200 bg-indigo-50/70 p-2.5 font-mono text-[11px] text-indigo-950">
            Inspected Citation Source: {inspectedSource}
          </div>
        )}
      </section>

      {/* Medication Reconciliation Table */}
      <section className="rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="mb-3 text-sm font-bold text-slate-900">
          Medication Reconciliation (Confirmed Use vs. Unconfirmed Pharmacy Receipts)
        </h2>
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="border-b border-slate-200 text-[11px] uppercase text-slate-500">
              <tr>
                <th className="py-2 pr-3">Product / Brand</th>
                <th className="py-2 pr-3">Normalized Ingredients</th>
                <th className="py-2 pr-3">Status</th>
                <th className="py-2">Clinical Note</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {myMeds.map((m) => (
                <tr key={m.id}>
                  <td className="py-2.5 pr-3 font-semibold">{m.brandName}</td>
                  <td className="py-2.5 pr-3">{m.genericIngredients}</td>
                  <td className="py-2.5 pr-3">
                    <span
                      className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
                        m.tier === "stopped" ? "bg-slate-200 text-slate-700" : "bg-emerald-100 text-emerald-800"
                      }`}
                    >
                      {m.tier === "stopped" ? "STOPPED" : "CONFIRMED ACTIVE"}
                    </span>
                  </td>
                  <td className="py-2.5 text-slate-600">{m.stopReason || m.dosage}</td>
                </tr>
              ))}
              {myPurchases.map((p) => (
                <tr key={p.id} className="bg-amber-50/40">
                  <td className="py-2.5 pr-3 font-semibold">{p.printedName}</td>
                  <td className="py-2.5 pr-3">{p.ingredientsSummary}</td>
                  <td className="py-2.5 pr-3">
                    <span className="rounded bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-900">
                      {p.useConfirmed ? "PURCHASE · USE CONFIRMED" : "PURCHASE · USE UNCONFIRMED"}
                    </span>
                  </td>
                  <td className="py-2.5 text-amber-900">
                    {p.sharedIngredientWarning ? (
                      <span className="inline-flex items-center gap-1">
                        <AlertTriangle className="h-3.5 w-3.5 shrink-0" /> {p.sharedIngredientWarning}
                      </span>
                    ) : (
                      "Receipt only — confirm with patient before adding to active list"
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
        {DEMO ? (
          <TrendChart
            title="Serum Creatinine (LOINC 2160-0)"
            points={LAB_SERIES["Serum Creatinine (LOINC 2160-0)"]}
            accentColor="#4f46e5"
          />
        ) : (
          <div className="rounded-xl border border-slate-200 bg-white p-5">
            <h2 className="mb-2 text-sm font-bold text-slate-900">Verified Numeric Lab Trends</h2>
            <p className="text-xs text-slate-500">
              Live numeric lab trends are rendered strictly from verified, unit-matched patient observations (no sample curves).
            </p>
          </div>
        )}

        {/* Clinician Correction & Audit Log */}
        <div className="rounded-xl border border-slate-200 bg-white p-5">
          <div className="mb-2 flex items-center gap-2">
            <FileCheck2 className="h-4 w-4 text-indigo-600" />
            <h2 className="text-sm font-bold text-slate-900">Clinician Correction & Provenance Workflow</h2>
          </div>
          <p className="mb-3 text-xs text-slate-500">
            Log attributed clinical corrections (triggers summary & timeline reindexing without erasing original records).
          </p>
          <form onSubmit={handleCorrection} className="flex gap-2">
            <input
              value={correctionNote}
              onChange={(e) => setCorrectionNote(e.target.value)}
              placeholder="e.g., Switched Envas 5mg -> Telmisartan 40mg due to ACE-i dry cough"
              className="flex-1 rounded-md border border-slate-300 px-3 py-2 text-xs"
            />
            <button
              type="submit"
              className="rounded-md bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700"
            >
              Record Correction
            </button>
          </form>
          <div className="mt-3 space-y-2">
            {correctionsLog.length === 0 ? (
              <div className="text-[11px] text-slate-400">
                Timeline records inspected: {myTimeline.length}. No corrections logged yet.
              </div>
            ) : (
              correctionsLog.map((c) => (
                <div key={c.id} className="rounded border border-indigo-100 bg-indigo-50/50 p-2 text-xs">
                  <div className="font-medium text-indigo-950">{c.note}</div>
                  <div className="text-[10px] text-indigo-700">
                    {c.author} · {c.date}
                  </div>
                </div>
              ))
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
