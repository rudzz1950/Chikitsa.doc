"use client";

import React, { useState } from "react";
import { CheckCircle2, HeartPulse, Plus } from "lucide-react";
import { useAppState } from "@/lib/store";

export default function SymptomsPage() {
  const { activeProfile, symptoms, addSymptom, updateSymptom } = useAppState();
  const [symptom, setSymptom] = useState("");
  const [onsetDate, setOnsetDate] = useState("2026-03-05");
  const [severity, setSeverity] = useState<"mild" | "moderate" | "severe">("mild");
  const [notes, setNotes] = useState("");

  const mySymptoms = symptoms.filter((s) => s.patientId === activeProfile.id);

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    if (!symptom.trim()) return;
    addSymptom({
      patientId: activeProfile.id,
      symptom: symptom.trim(),
      onsetDate,
      severity,
      status: "active",
      notes: notes.trim() || "Patient-reported symptom entry",
    });
    setSymptom("");
    setNotes("");
  };

  return (
    <div className="max-w-3xl space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Symptom Log — {activeProfile.name}</h1>
        <p className="text-xs text-slate-500">
          Patient-reported symptoms are preserved with onset dates and severity, visually separate from clinician diagnoses.
        </p>
      </div>

      <form onSubmit={handleSubmit} className="space-y-3 rounded-xl border border-slate-200 bg-white p-5">
        <h2 className="text-sm font-semibold text-slate-900">Log a New Symptom</h2>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <input
            placeholder="Symptom (e.g., Dry cough, Dizziness)"
            value={symptom}
            onChange={(e) => setSymptom(e.target.value)}
            required
            className="rounded-md border border-slate-300 px-3 py-2 text-xs sm:col-span-2"
          />
          <input
            type="date"
            value={onsetDate}
            onChange={(e) => setOnsetDate(e.target.value)}
            className="rounded-md border border-slate-300 px-3 py-2 text-xs"
          />
        </div>
        <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
          <select
            value={severity}
            onChange={(e) => setSeverity(e.target.value as "mild" | "moderate" | "severe")}
            className="rounded-md border border-slate-300 px-3 py-2 text-xs"
          >
            <option value="mild">Mild</option>
            <option value="moderate">Moderate</option>
            <option value="severe">Severe (Review urgent red flags)</option>
          </select>
          <input
            placeholder="Notes (triggers, nocturnal worsening, duration...)"
            value={notes}
            onChange={(e) => setNotes(e.target.value)}
            className="rounded-md border border-slate-300 px-3 py-2 text-xs sm:col-span-2"
          />
        </div>
        <button
          type="submit"
          className="inline-flex items-center gap-1.5 rounded-lg bg-teal-600 px-4 py-2 text-xs font-semibold text-white hover:bg-teal-700"
        >
          <Plus className="h-3.5 w-3.5" /> Record Symptom
        </button>
      </form>

      <div className="space-y-3">
        {mySymptoms.map((s) => (
          <div key={s.id} className="rounded-xl border border-slate-200 bg-white p-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-2">
                <HeartPulse className="h-4 w-4 text-rose-600" />
                <span className="text-sm font-bold text-slate-900">{s.symptom}</span>
                <span className="rounded bg-slate-100 px-2 py-0.5 text-[11px] font-medium capitalize text-slate-700">
                  {s.severity}
                </span>
              </div>
              <button
                onClick={() =>
                  updateSymptom(s.id, { status: s.status === "active" ? "resolved" : "active" })
                }
                className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                <CheckCircle2 className="h-3.5 w-3.5" />
                {s.status === "active" ? "Mark Resolved" : "Reopen Symptom"}
              </button>
            </div>
            <p className="mt-1.5 text-xs text-slate-600">{s.notes}</p>
            <div className="mt-1 text-[11px] text-slate-400">
              Onset: {s.onsetDate} · Status: <strong>{s.status}</strong> · ID: {s.id}
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
