"use client";

import React, { useState } from "react";
import { Activity, Camera, Check, FileUp, Link2, X } from "lucide-react";
import { API_BASE, useAppState } from "@/lib/store";
import type { UploadJob } from "@/lib/types";

export default function UploadsPage() {
  const {
    activeProfile,
    session,
    backendMode,
    refreshFromBackend,
    uploadJobs,
    addUploadJob,
    uploadDocumentFile,
    updateCandidateDecision,
    commitReviewJob,
  } = useAppState();
  const [activeTab, setActiveTab] = useState<"document" | "abdm" | "wearable">("document");
  const [days, setDays] = useState<Record<string, string>>({});
  const [filename, setFilename] = useState("apollo_opd_rx_2026_03.pdf");
  const [docType, setDocType] = useState<UploadJob["docType"]>("opd_prescription");

  // ABDM HIU Sandbox Capture state
  const [abhaAddress, setAbhaAddress] = useState("patient.demo@sbx");
  const [abdmConsentId, setAbdmConsentId] = useState<string | null>(null);
  const [abdmStatusMsg, setAbdmStatusMsg] = useState<string | null>(null);

  // Wearable Import state
  const [wearableStatusMsg, setWearableStatusMsg] = useState<string | null>(null);

  if (!activeProfile) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-6 text-xs text-slate-600">
        Sign in to an authorized patient profile to upload records, link ABDM records, or sync wearables.
      </div>
    );
  }

  const myJobs = uploadJobs.filter((j) => j.patientId === activeProfile.id);

  const handleAbdmRequestAndGrant = async () => {
    if (!session.accessToken) {
      setAbdmStatusMsg("Live authentication required for ABDM sandbox consent requests.");
      return;
    }
    setAbdmStatusMsg("Requesting ABDM HIU consent artifact...");
    try {
      const reqRes = await fetch(`${API_BASE}/v1/patients/${activeProfile.id}/abdm/consent-requests`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${session.accessToken}`,
        },
        body: JSON.stringify({
          abha_address: abhaAddress,
          purpose: "CAREMGT",
          hi_types: ["Prescription", "DiagnosticReport", "OPConsultation", "DischargeSummary"],
          date_range_from: "2020-01-01",
          date_range_to: "2026-12-31",
        }),
      });
      if (!reqRes.ok) {
        setAbdmStatusMsg(`ABDM consent request rejected (HTTP ${reqRes.status}).`);
        return;
      }
      const created = (await reqRes.json()) as { consent_id: string };
      const grantRes = await fetch(
        `${API_BASE}/v1/patients/${activeProfile.id}/abdm/consents/${created.consent_id}/grant`,
        {
          method: "POST",
          headers: { Authorization: `Bearer ${session.accessToken}` },
        }
      );
      if (grantRes.ok) {
        setAbdmConsentId(created.consent_id);
        setAbdmStatusMsg(`ABDM Sandbox Consent ${created.consent_id} GRANTED for ${abhaAddress}. Ready to ingest FHIR R4 bundle.`);
      }
    } catch {
      setAbdmStatusMsg("ABDM API unreachable. Ensure backend/main.py is running.");
    }
  };

  const handleAbdmBundleFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !abdmConsentId || !session.accessToken) {
      setAbdmStatusMsg("Grant an ABDM consent artifact first, then choose a FHIR R4 Bundle JSON file.");
      return;
    }
    try {
      const parsed = JSON.parse(await file.text()) as Record<string, unknown>;
      const res = await fetch(`${API_BASE}/v1/patients/${activeProfile.id}/abdm/ingest-bundle`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${session.accessToken}`,
        },
        body: JSON.stringify({ consent_id: abdmConsentId, hip_id: "HIP-SANDBOX-01", bundle: parsed }),
      });
      if (!res.ok) {
        setAbdmStatusMsg(`ABDM bundle rejected (HTTP ${res.status}): subject or consent mismatch.`);
        return;
      }
      const data = (await res.json()) as { accepted_records: unknown[]; skipped_out_of_scope: string[] };
      await refreshFromBackend(activeProfile.id);
      setAbdmStatusMsg(
        `Ingested ${data.accepted_records.length} ABDM record(s) into PostgreSQL RLS timeline (${data.skipped_out_of_scope.length} skipped out-of-scope).`
      );
    } catch {
      setAbdmStatusMsg("Invalid FHIR Bundle JSON or backend unreachable.");
    }
  };

  const handleWearableFile = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    e.target.value = "";
    if (!file || !session.accessToken) {
      setWearableStatusMsg("Live authentication required to import consented wearable data.");
      return;
    }
    const isXml = file.name.toLowerCase().endsWith(".xml");
    try {
      const rawText = await file.text();
      const res = await fetch(`${API_BASE}/v1/patients/${activeProfile.id}/wearables/import`, {
        method: "POST",
        headers: {
          "Content-Type": "application/json",
          Authorization: `Bearer ${session.accessToken}`,
        },
        body: JSON.stringify({
          source: isXml ? "apple_health_xml" : "health_connect_json",
          payload: isXml ? rawText : JSON.parse(rawText),
          consented: true,
        }),
      });
      if (!res.ok) {
        setWearableStatusMsg(`Wearable import failed (HTTP ${res.status}).`);
        return;
      }
      const data = (await res.json()) as {
        samples_ingested: number;
        fhir_observations_persisted: number;
        anomalies: unknown[];
      };
      await refreshFromBackend(activeProfile.id);
      setWearableStatusMsg(
        `Imported ${data.samples_ingested} sample(s) -> ${data.fhir_observations_persisted} gap-safe FHIR Observation(s), ${data.anomalies.length} anomaly alert(s).`
      );
    } catch {
      setWearableStatusMsg("Failed to parse wearable export or backend unreachable.");
    }
  };

  const handleUpload = (e: React.FormEvent) => {
    e.preventDefault();
    if (backendMode === "live" || !filename.trim()) return;
    addUploadJob(filename.trim(), docType);
  };

  const handleFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    await uploadDocumentFile(file, docType);
    e.target.value = "";
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">Capture, ABDM Pull, Wearable Sync & Extraction Review</h1>
        <p className="text-xs text-slate-500">
          Snap a prescription or medicine pack on mobile, pull consented ABDM FHIR bundles, or import Apple Health /
          Health Connect traces. Every extracted field stays staged until human review.
        </p>
      </div>

      {/* Multi-Channel Ingestion Switcher */}
      <div className="flex flex-wrap gap-2">
        <button
          type="button"
          onClick={() => setActiveTab("document")}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold ${
            activeTab === "document" ? "bg-teal-600 text-white" : "border border-slate-200 bg-white text-slate-700"
          }`}
        >
          <Camera className="h-3.5 w-3.5" /> Camera & Document Upload
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("abdm")}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold ${
            activeTab === "abdm" ? "bg-teal-600 text-white" : "border border-slate-200 bg-white text-slate-700"
          }`}
        >
          <Link2 className="h-3.5 w-3.5" /> ABDM / ABHA Sandbox Pull
        </button>
        <button
          type="button"
          onClick={() => setActiveTab("wearable")}
          className={`inline-flex items-center gap-1.5 rounded-lg px-3 py-1.5 text-xs font-semibold ${
            activeTab === "wearable" ? "bg-teal-600 text-white" : "border border-slate-200 bg-white text-slate-700"
          }`}
        >
          <Activity className="h-3.5 w-3.5" /> Apple Health / Health Connect
        </button>
      </div>

      {activeTab === "abdm" && (
        <div className="space-y-3 rounded-xl border border-teal-200 bg-white p-4 text-xs">
          <div className="font-semibold text-teal-900">ABDM HIU Sandbox Consent & FHIR R4 Bundle Pull</div>
          <div className="flex flex-wrap items-end gap-3">
            <div className="flex-1 min-w-[200px]">
              <label className="block text-xs font-medium text-slate-600">ABHA Address (Sandbox)</label>
              <input
                value={abhaAddress}
                onChange={(e) => setAbhaAddress(e.target.value)}
                placeholder="name@sbx"
                className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-xs"
              />
            </div>
            <button
              type="button"
              onClick={handleAbdmRequestAndGrant}
              className="rounded-lg bg-teal-600 px-4 py-2 text-xs font-semibold text-white hover:bg-teal-700"
            >
              1. Request & Grant ABDM Consent
            </button>
            <label className="cursor-pointer rounded-lg border border-teal-600 px-4 py-2 text-xs font-semibold text-teal-700 hover:bg-teal-50">
              2. Ingest FHIR R4 Bundle (.json)
              <input type="file" accept=".json" onChange={handleAbdmBundleFile} className="hidden" />
            </label>
          </div>
          {abdmStatusMsg && <div className="rounded bg-slate-50 p-2.5 font-mono text-[11px] text-slate-800">{abdmStatusMsg}</div>}
        </div>
      )}

      {activeTab === "wearable" && (
        <div className="space-y-3 rounded-xl border border-indigo-200 bg-white p-4 text-xs">
          <div className="font-semibold text-indigo-900">Consented Wearable Import (Gap-Preserving Daily Aggregation)</div>
          <p className="text-slate-600">
            Upload an Apple Health <code>export.xml</code> or Android Health Connect <code>.json</code> export. Missing
            days remain explicit gaps and are never interpolated.
          </p>
          <input
            type="file"
            accept=".xml,.json"
            onChange={handleWearableFile}
            className="block w-full text-xs text-slate-700 file:mr-2 file:rounded-md file:border-0 file:bg-indigo-50 file:px-3 py-1.5 file:text-xs file:font-semibold file:text-indigo-700 hover:file:bg-indigo-100"
          />
          {wearableStatusMsg && <div className="rounded bg-slate-50 p-2.5 font-mono text-[11px] text-slate-800">{wearableStatusMsg}</div>}
        </div>
      )}

      {activeTab === "document" && (
      <form onSubmit={handleUpload} className="flex flex-wrap items-end gap-3 rounded-xl border border-slate-200 bg-white p-4">
        <div className="flex flex-col gap-1">
          <label className="block text-xs font-medium text-slate-600">Mobile Camera Capture</label>
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg bg-teal-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-teal-700">
            <Camera className="h-4 w-4" /> Snap Rx / Medicine Pack
            <input
              type="file"
              accept="image/*"
              capture="environment"
              onChange={handleFileChange}
              className="hidden"
            />
          </label>
        </div>
        <div className="flex-1 min-w-[200px]">
          <label className="block text-xs font-medium text-slate-600">
            Upload File ({backendMode === "live" ? "Live PostgreSQL Vault" : "Offline Staging"})
          </label>
          <input
            type="file"
            accept=".pdf,.png,.jpg,.jpeg,.json"
            onChange={handleFileChange}
            className="mt-1 block w-full text-xs text-slate-700 file:mr-2 file:rounded-md file:border-0 file:bg-teal-50 file:px-3 file:py-1.5 file:text-xs file:font-semibold file:text-teal-700 hover:file:bg-teal-100"
          />
        </div>
        <div hidden={backendMode === "live"} className="flex-1 min-w-[180px]">
          <label className="block text-xs font-medium text-slate-600">Or Quick Synthetic Filename</label>
          <input
            value={filename}
            onChange={(e) => setFilename(e.target.value)}
            className="mt-1 w-full rounded-md border border-slate-300 px-3 py-2 text-xs"
          />
        </div>
        <div>
          <label className="block text-xs font-medium text-slate-600">Document Type</label>
          <select
            value={docType}
            onChange={(e) => setDocType(e.target.value as UploadJob["docType"])}
            className="mt-1 rounded-md border border-slate-300 px-3 py-2 text-xs"
          >
            <option value="opd_prescription">OPD Prescription</option>
            <option value="lab_report">Laboratory Report PDF</option>
            <option value="pharmacy_receipt">Pharmacy Receipt</option>
          </select>
        </div>
        <button
          hidden={backendMode === "live"} type="submit"
          className="inline-flex items-center gap-1.5 rounded-lg bg-teal-600 px-4 py-2 text-xs font-semibold text-white hover:bg-teal-700"
        >
          <FileUp className="h-4 w-4" /> Queue Synthetic Extraction
        </button>
      </form>
      )}

      <div className="space-y-5">
        {myJobs.map((job) => (
          <div key={job.id} className="rounded-xl border border-slate-200 bg-white p-5 shadow-xs">
            <div className="mb-4 flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
              <div>
                <div className="text-sm font-bold text-slate-900">{job.filename}</div>
                <div className="text-[11px] text-slate-500">
                  Job {job.id} · Uploaded {job.uploadedAt} · Type: {job.docType}
                </div>
              </div>
              <span
                className={`rounded-full px-3 py-1 text-xs font-semibold ${
                  job.state === "Accepted"
                    ? "bg-emerald-100 text-emerald-800"
                    : job.state === "Rejected"
                      ? "bg-rose-100 text-rose-800"
                      : "bg-amber-100 text-amber-800"
                }`}
              >
                State: {job.state}
              </span>
            </div>

            <div className="grid grid-cols-1 gap-5 lg:grid-cols-2">
              {/* Left: Original Source Preview */}
              <div className="rounded-lg border border-slate-200 bg-slate-50 p-4">
                <div className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Original Document Preview (Immutable Evidence)
                </div>
                <pre className="whitespace-pre-wrap font-mono text-xs leading-relaxed text-slate-800">
                  {job.sourcePreviewText}
                </pre>
              </div>

              {/* Right: Editable Extraction Candidates */}
              <div className="space-y-2.5">
                <div className="text-xs font-semibold uppercase tracking-wide text-slate-500">
                  Extracted Candidates (Edit, Accept, or Reject)
                </div>
                {job.candidates.map((c) => (
                  <div
                    key={c.id}
                    className={`rounded-lg border p-3 text-xs ${
                      c.status === "illegible" || c.status === "uncertain"
                        ? "border-amber-300 bg-amber-50/50"
                        : "border-slate-200 bg-white"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-slate-900">{c.label}</span>
                      <span className="text-[11px] text-slate-500">
                        {c.status.toUpperCase()} · conf {(c.confidence * 100).toFixed(0)}%
                      </span>
                    </div>
                    <input
                      value={c.value}
                      disabled={job.state !== "Review"}
                      placeholder="Enter verified value..."
                      onChange={(e) =>
                        updateCandidateDecision(job.id, c.id, "accepted", e.target.value)
                      }
                      className="mt-1.5 w-full rounded border border-slate-300 bg-white px-2.5 py-1 text-xs"
                    />
                    <div className="mt-1 text-[11px] text-slate-500">Raw text: &ldquo;{c.rawText}&rdquo;</div>
                    {c.reviewNote && (
                      <div className="mt-1 text-[11px] font-medium text-amber-800">{c.reviewNote}</div>
                    )}
                    {job.state === "Review" && (
                      <div className="mt-2 flex gap-2">
                        <button
                          onClick={() => updateCandidateDecision(job.id, c.id, "accepted")}
                          className={`inline-flex items-center gap-1 rounded px-2.5 py-1 text-[11px] font-semibold ${
                            c.decision === "accepted"
                              ? "bg-emerald-600 text-white"
                              : "bg-emerald-50 text-emerald-800 hover:bg-emerald-100"
                          }`}
                        >
                          <Check className="h-3 w-3" /> Accept
                        </button>
                        <button
                          onClick={() => updateCandidateDecision(job.id, c.id, "rejected")}
                          className={`inline-flex items-center gap-1 rounded px-2.5 py-1 text-[11px] font-semibold ${
                            c.decision === "rejected"
                              ? "bg-rose-600 text-white"
                              : "bg-rose-50 text-rose-800 hover:bg-rose-100"
                          }`}
                        >
                          <X className="h-3 w-3" /> Reject
                        </button>
                      </div>
                    )}
                  </div>
                ))}

                {job.state === "Review" && job.isLiveBackendJob && (
                  <label className="block py-3 text-sm">Confirm clinical event date
                    <input type="date" className="ml-2 rounded border p-2" value={days[job.id] || ""}
                      onChange={e => setDays({...days, [job.id]: e.target.value})} />
                  </label>
                )}
                {job.state === "Review" && (
                  <button
                    onClick={() => commitReviewJob(job.id, days[job.id])}
                    className="w-full rounded-lg bg-slate-900 py-2 text-xs font-semibold text-white hover:bg-slate-800"
                  >
                    Commit Accepted Fields with Provenance
                  </button>
                )}
              </div>
            </div>
          </div>
        ))}
      </div>
    </div>
  );
}
