"use client";

import React, { useEffect, useState } from "react";
import { Calendar, FileText, Hospital, X } from "lucide-react";
import { useAppState } from "@/lib/store";
import type { TimelineEvent } from "@/lib/types";

interface CohortVisit {
  id: string;
  date: string;
  reason: string;
  status: string;
}

export default function TimelinePage() {
  const { activeProfile, timeline } = useAppState();
  const [selectedSource, setSelectedSource] = useState<TimelineEvent | null>(null);
  const [cohortVisits, setCohortVisits] = useState<CohortVisit[]>([]);
  const [show25Yr, setShow25Yr] = useState(false);

  const profileEvents = timeline
    .filter((e) => e.patientId === activeProfile.id)
    .sort((a, b) => b.eventDate.localeCompare(a.eventDate));

  useEffect(() => {
    const caseId = activeProfile.cohortCaseId;
    if (!caseId) {
      setCohortVisits([]);
      return;
    }
    fetch(`/api/cohort/${caseId}`)
      .then((r) => (r.ok ? r.json() : null))
      .then((data) => {
        if (data?.encounters) setCohortVisits(data.encounters);
      })
      .catch(() => setCohortVisits([]));
  }, [activeProfile.cohortCaseId]);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-900">Chronological Medical Timeline</h1>
          <p className="text-xs text-slate-500">
            Sorted by clinical event date with separate ingestion timestamps and original source inspection.
          </p>
        </div>
        {cohortVisits.length > 0 && (
          <button
            onClick={() => setShow25Yr((v) => !v)}
            className="rounded-lg border border-teal-600 bg-teal-50 px-3.5 py-2 text-xs font-semibold text-teal-800 hover:bg-teal-100"
          >
            {show25Yr
              ? "Hide 25-Year Synthetic Cohort Visits"
              : `Inspect Full 25-Year History (${cohortVisits.length} visits from ${activeProfile.cohortCaseId})`}
          </button>
        )}
      </div>

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="space-y-3 lg:col-span-2">
          {profileEvents.map((evt) => (
            <div key={evt.id} className="rounded-xl border border-slate-200 bg-white p-4 shadow-xs">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2 text-xs font-semibold text-teal-700">
                  <Calendar className="h-3.5 w-3.5" />
                  <span>{evt.eventDate}</span>
                  <span className="rounded bg-slate-100 px-2 py-0.5 text-[10px] uppercase text-slate-600">
                    {evt.category}
                  </span>
                  <span
                    className={`rounded px-2 py-0.5 text-[10px] font-semibold ${
                      evt.verificationState === "verified"
                        ? "bg-emerald-100 text-emerald-800"
                        : evt.verificationState === "unconfirmed"
                          ? "bg-amber-100 text-amber-800"
                          : "bg-sky-100 text-sky-800"
                    }`}
                  >
                    {evt.verificationState.replace("_", " ")}
                  </span>
                </div>
                <button
                  onClick={() => setSelectedSource(evt)}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-200 px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-50"
                >
                  <FileText className="h-3.5 w-3.5" /> View Source ({evt.sourceRef})
                </button>
              </div>
              <h3 className="mt-2 text-sm font-semibold text-slate-900">{evt.title}</h3>
              <p className="mt-1 text-xs text-slate-600">{evt.summary}</p>
              <div className="mt-2 flex flex-wrap items-center gap-3 text-[11px] text-slate-400">
                <span className="inline-flex items-center gap-1">
                  <Hospital className="h-3 w-3" /> {evt.hospital} · {evt.doctor}
                </span>
                <span>Ingested: {evt.ingestedAt}</span>
              </div>
            </div>
          ))}

          {show25Yr && cohortVisits.length > 0 && (
            <div className="rounded-xl border border-slate-200 bg-white p-4">
              <h2 className="mb-3 text-sm font-semibold text-slate-900">
                25-Year Longitudinal Encounters ({activeProfile.cohortCaseId} · 2001–2026)
              </h2>
              <div className="max-h-96 space-y-1.5 overflow-y-auto pr-2">
                {cohortVisits.map((v) => (
                  <div
                    key={v.id}
                    className="flex items-center justify-between rounded border border-slate-100 bg-slate-50 px-3 py-2 text-xs"
                  >
                    <div>
                      <span className="font-mono font-semibold text-teal-700">{v.date.slice(0, 10)}</span>
                      <span className="ml-3 text-slate-800">{v.reason}</span>
                    </div>
                    <span className="font-mono text-[10px] text-slate-500">Encounter/{v.id}</span>
                  </div>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Source Viewer Panel */}
        <div className="rounded-xl border border-slate-200 bg-white p-4">
          <div className="mb-3 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900">Original Source Viewer</h2>
            {selectedSource && (
              <button onClick={() => setSelectedSource(null)} className="text-slate-400 hover:text-slate-700">
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
          {selectedSource ? (
            <div className="space-y-3 text-xs">
              <div className="rounded-md bg-slate-100 p-2.5 font-mono text-[11px] text-slate-700">
                <div>Record Ref: {selectedSource.sourceRef}</div>
                <div>Event Date: {selectedSource.eventDate}</div>
                <div>Ingested At: {selectedSource.ingestedAt}</div>
                <div>Source Org: {selectedSource.hospital}</div>
              </div>
              <div className="rounded-md border border-slate-200 bg-slate-50 p-3 leading-relaxed text-slate-800">
                {selectedSource.sourceExcerpt}
              </div>
            </div>
          ) : (
            <p className="text-xs text-slate-500">
              Select <strong>View Source</strong> on any timeline card to inspect the immutable evidence excerpt and
              provenance metadata.
            </p>
          )}
        </div>
      </div>
    </div>
  );
}
