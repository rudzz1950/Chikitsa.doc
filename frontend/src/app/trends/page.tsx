"use client";

import React from "react";
import { TrendChart } from "@/components/TrendChart";
import { LAB_SERIES, WEARABLE_SERIES } from "@/lib/mockData";
import { useAppState } from "@/lib/store";

export default function TrendsPage() {
  const { activeProfile } = useAppState();

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Laboratory & Wearable Trends — {activeProfile.name}</h1>
        <p className="text-xs text-slate-500">
          Comparable LOINC + UCUM measurements plotted by event date. Shaded yellow intervals mark missing periods and
          are never interpolated as measurements.
        </p>
      </div>

      {activeProfile.id !== "PAT-IN-001" ? (
        <div className="rounded-xl border border-slate-200 bg-white p-6 text-xs text-slate-600">
          No longitudinal wearable or renal/diabetic lab anomalies recorded for {activeProfile.name} ({activeProfile.id}).
          Strict tenant isolation ensures PAT-IN-001 measurements never render here.
        </div>
      ) : (
        <>
          <section className="space-y-3">
            <h2 className="text-sm font-semibold text-slate-800">Longitudinal Laboratory Panels</h2>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              {Object.entries(LAB_SERIES).map(([title, pts]) => (
                <TrendChart key={title} title={title} points={pts} accentColor="#0f766e" />
              ))}
            </div>
          </section>

          <section className="space-y-3">
            <h2 className="text-sm font-semibold text-slate-800">Wearable Daily Summaries (Aggregated · Gaps Preserved)</h2>
            <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
              {Object.entries(WEARABLE_SERIES).map(([title, pts]) => (
                <TrendChart key={title} title={title} points={pts} accentColor="#4f46e5" />
              ))}
            </div>
          </section>
        </>
      )}
    </div>
  );
}
