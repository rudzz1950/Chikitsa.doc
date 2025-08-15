"use client";

import React, { createContext, useContext, useState } from "react";
import {
  INITIAL_CONSENTS,
  INITIAL_MEDICATIONS,
  INITIAL_PROFILES,
  INITIAL_PURCHASES,
  INITIAL_SYMPTOMS,
  INITIAL_TIMELINE,
  INITIAL_UPLOAD_JOBS,
} from "./mockData";
import type {
  ConsentGrant,
  MedicationItem,
  PatientProfile,
  PurchaseItem,
  SymptomLog,
  TimelineEvent,
  UploadJob,
} from "./types";

interface SessionState {
  authenticated: boolean;
  role: "patient" | "clinician";
  accessToken: string | null;
  doctorName?: string;
}

interface AppContextValue {
  session: SessionState;
  backendMode: "live" | "offline";
  liveIpsMarkdown: string | null;
  refreshFromBackend: (patientId?: string, tokenOverride?: string | null) => Promise<void>;
  loginAsPatient: (name: string, phone: string, email: string) => Promise<void>;
  loginAsClinician: (doctorName: string, regId: string) => void;
  logout: () => void;
  profiles: PatientProfile[];
  activeProfileId: string;
  activeProfile: PatientProfile;
  setActiveProfileId: (id: string) => void;
  addDependentProfile: (name: string, birthDate: string) => Promise<void>;
  updateProfile: (patch: Partial<PatientProfile>) => void;
  verifyContact: (channel: "phone" | "email") => void;
  timeline: TimelineEvent[];
  medications: MedicationItem[];
  purchases: PurchaseItem[];
  confirmPurchaseUse: (purchaseId: string) => Promise<void>;
  symptoms: SymptomLog[];
  addSymptom: (item: Omit<SymptomLog, "id">) => Promise<void>;
  updateSymptom: (id: string, patch: Partial<SymptomLog>) => void;
  uploadJobs: UploadJob[];
  addUploadJob: (filename: string, docType: UploadJob["docType"]) => void;
  uploadDocumentFile: (file: File, docType: UploadJob["docType"]) => Promise<void>;
  updateCandidateDecision: (
    jobId: string,
    fieldId: string,
    decision: "accepted" | "rejected",
    editedValue?: string
  ) => void;
  commitReviewJob: (jobId: string, eventDay?: string) => Promise<void>;
  consents: ConsentGrant[];
  toggleConsent: (grantId: string) => void;
  grantClinicianAccess: (doctorLabel: string, purpose: string) => void;
  correctionsLog: { id: string; date: string; note: string; author: string }[];
  addClinicianCorrection: (note: string) => Promise<void>;
}

const AppContext = createContext<AppContextValue | null>(null);

export const DEMO = process.env.NEXT_PUBLIC_SYNTHETIC_DEMO === "true";
export const API_BASE = process.env.NEXT_PUBLIC_API_URL || "/api";

function isLiveToken(token: string | null | undefined): token is string {
  return Boolean(
    token &&
      token !== "demo-synthetic-token" &&
      token !== "demo-local-token" &&
      !token.startsWith("clinician-")
  );
}

function mapRecordKindToCategory(kind: string): TimelineEvent["category"] {
  if (kind === "Condition") return "condition";
  if (kind.startsWith("Medication")) return "medication";
  if (kind === "Purchase") return "purchase";
  if (kind === "DiagnosticReport") return "imaging";
  if (kind === "Observation") return "lab";
  return "encounter";
}

export function AppStateProvider({ children }: { children: React.ReactNode }) {
  const [session, setSession] = useState<SessionState>({
    authenticated: DEMO,
    role: "patient",
    accessToken: DEMO ? "demo-synthetic-token" : null,
  });
  const [backendMode, setBackendMode] = useState<"live" | "offline">("offline");
  const [liveIpsMarkdown, setLiveIpsMarkdown] = useState<string | null>(null);
  const [profiles, setProfiles] = useState<PatientProfile[]>(DEMO ? INITIAL_PROFILES : []);
  const [activeProfileId, selectProfile] = useState<string>(DEMO ? "PAT-IN-001" : "");
  const generation = React.useRef(0);
  const [error, setError] = useState("");
  const setActiveProfileId = (id: string) => {
    generation.current++;
    selectProfile(id);
    setLiveIpsMarkdown(null);
    if (isLiveToken(session.accessToken)) void refreshFromBackend(id);
  };
  const [timeline, setTimeline] = useState<TimelineEvent[]>(DEMO ? INITIAL_TIMELINE : []);
  const [medications, setMedications] = useState<MedicationItem[]>(DEMO ? INITIAL_MEDICATIONS : []);
  const [purchases, setPurchases] = useState<PurchaseItem[]>(DEMO ? INITIAL_PURCHASES : []);
  const [symptoms, setSymptoms] = useState<SymptomLog[]>(DEMO ? INITIAL_SYMPTOMS : []);
  const [uploadJobs, setUploadJobs] = useState<UploadJob[]>(DEMO ? INITIAL_UPLOAD_JOBS : []);
  const [consents, setConsents] = useState<ConsentGrant[]>(DEMO ? INITIAL_CONSENTS : []);
  const [correctionsLog, setCorrectionsLog] = useState<
    { id: string; date: string; note: string; author: string }[]
  >([]);

  const activeProfile = profiles.find((p) => p.id === activeProfileId) || profiles[0];

  const refreshFromBackend = async (patientId?: string, tokenOverride?: string | null) => {
    const token = tokenOverride !== undefined ? tokenOverride : session.accessToken;
    const pid = patientId || activeProfileId;
    const requestId = ++generation.current;
    if (!isLiveToken(token)) return;
    try {
      const headers = { Authorization: `Bearer ${token}` };
      const [tlRes, ipsRes] = await Promise.all([
        fetch(`${API_BASE}/v1/patients/${pid}/timeline?limit=200`, { headers }),
        fetch(`${API_BASE}/v1/patients/${pid}/ips`, { headers }),
      ]);
      if (!tlRes.ok || !ipsRes.ok) throw new Error();
      const ips = (await ipsRes.json()) as { ips_markdown?: string };
      if (tlRes.ok) {
        const rows = (await tlRes.json()) as Array<{
          source_id: string;
          kind: string;
          event_day: string;
          payload: Record<string, unknown>;
          evidence: Record<string, unknown>;
          recorded_at?: string;
        }>;
        const mapped: TimelineEvent[] = rows.map((r) => {
          const val =
            (r.payload?.value as string) ||
            (r.payload?.reviewed_text as string) ||
            (r.payload?.product_as_printed as string) ||
            JSON.stringify(r.payload || {});
          return {
            id: r.source_id,
            patientId: pid,
            eventDate: String(r.event_day).slice(0, 10),
            ingestedAt: r.recorded_at || new Date().toISOString(),
            hospital: String(r.evidence?.source || "PostgreSQL RLS Clinical Store"),
            doctor: r.kind,
            category: mapRecordKindToCategory(r.kind),
            title: `${r.kind}: ${val}`.slice(0, 120),
            summary: val,
            sourceRef: r.source_id,
            sourceExcerpt: JSON.stringify(r.payload || {}),
            verificationState: r.kind === "Purchase" ? "unconfirmed" : "patient_reported",
          };
        });
        if (requestId !== generation.current) return;
        setError("");
        setTimeline((prev) => [
          ...mapped,
          ...prev.filter((e) => e.patientId !== pid),
        ]);
        setBackendMode("live");
      }
      setLiveIpsMarkdown(ips.ips_markdown || null);
    } catch {
      if (requestId !== generation.current) return;
      setTimeline([]);
      setLiveIpsMarkdown(null);
      setError("Records unavailable. Check your session and retry.");
    }
  };

  const loginAsPatient = async (name: string, phone: string, email: string) => {
    if (DEMO) {
      setSession({ authenticated: true, role: "patient", accessToken: "demo-local-token" });
      return;
    }
    let token = "";
    let livePatientId: string | null = null;
    try {
      // Attempt live FastAPI backend/main.py registration if running
      const res = await fetch(`${API_BASE}/v1/register`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          name,
          phone: phone || undefined,
          email: email || undefined,
        }),
      });
      if (res.ok) {
        const data = (await res.json()) as { patient_id?: string; access_token?: string };
        if (data.access_token) token = data.access_token;
        if (data.patient_id) livePatientId = data.patient_id;
      }
    } catch {
      throw new Error("Registration unavailable");
    }
    if (!livePatientId || !isLiveToken(token)) throw new Error("Registration unavailable");
    setSession({ authenticated: true, role: "patient", accessToken: token });
    if (livePatientId && isLiveToken(token)) {
      setBackendMode("live");
      setProfiles((prev) => {
        if (prev.some((p) => p.id === livePatientId)) return prev;
        return [
          {
            id: livePatientId,
            name,
            birthDate: "",
            gender: "other",
            bloodGroup: "Unknown",
            phone: phone || "",
            phoneVerified: false,
            email: email || "",
            emailVerified: false,
            emergencyContact: "Unset",
            address: "Live PostgreSQL RLS Profile",
          },
        ];
      });
      setActiveProfileId(livePatientId);
      await refreshFromBackend(livePatientId, token);
    } else {
      setBackendMode("offline");
    }
  };

  const loginAsClinician = (doctorName: string, regId: string) => {
    if (!DEMO) return;
    setSession({
      authenticated: true,
      role: "clinician",
      accessToken: `clinician-${regId}`,
      doctorName: `${doctorName} (${regId})`,
    });
  };

  const logout = () => {
    generation.current++;
    setError("");
    if (isLiveToken(session.accessToken)) {
      void fetch(API_BASE + "/v1/auth/logout", { method: "POST", headers: { Authorization: "Bearer " + session.accessToken } }).catch(() => undefined);
      setProfiles([]); setTimeline([]); setUploadJobs([]); setMedications([]); setPurchases([]);
      setSymptoms([]); setConsents([]); setCorrectionsLog([]); selectProfile("");
    }
    setBackendMode("offline");
    setLiveIpsMarkdown(null);
    setSession({ authenticated: false, role: "patient", accessToken: null });
  };

  const addDependentProfile = async (name: string, birthDate: string) => {
    let newId = `PAT-DEP-${Math.floor(100 + Math.random() * 900)}`;
    if (isLiveToken(session.accessToken)) {
      try {
        const res = await fetch(`${API_BASE}/v1/profiles`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${session.accessToken}`,
          },
          body: JSON.stringify({ name }),
        });
        if (res.ok) {
          const data = (await res.json()) as { id: string };
          newId = data.id;
        } else throw new Error();
      } catch {
        setError("Profile creation failed."); return;
      }
    }
    setProfiles((prev) => [
      ...prev,
      {
        id: newId,
        name,
        birthDate,
        gender: "other",
        bloodGroup: "Unknown",
        phone: activeProfile.phone,
        phoneVerified: false,
        email: "",
        emailVerified: false,
        emergencyContact: activeProfile.name,
        address: activeProfile.address,
      },
    ]);
  };

  const updateProfile = (patch: Partial<PatientProfile>) => {
    setProfiles((prev) =>
      prev.map((p) => (p.id === activeProfileId ? { ...p, ...patch } : p))
    );
  };

  const verifyContact = (channel: "phone" | "email") => {
    updateProfile(channel === "phone" ? { phoneVerified: true } : { emailVerified: true });
  };

  const confirmPurchaseUse = async (purchaseId: string) => {
    const target = purchases.find((p) => p.id === purchaseId);
    if (!target) return;
    const today = new Date().toISOString().slice(0, 10);
    if (isLiveToken(session.accessToken)) {
      try {
        const saved = await fetch(`${API_BASE}/v1/patients/${target.patientId}/records`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${session.accessToken}`,
          },
          body: JSON.stringify({
            kind: "MedicationStatement",
            day: today,
            value: `${target.printedName} (${target.ingredientsSummary})`,
            status: "active",
            evidence: `patient-confirmed-receipt:${target.receiptRef}`,
          }),
        });
        if (!saved.ok) throw new Error();
      } catch {
        setError("Could not save this change. Please retry."); return;
      }
    }
    setPurchases((prev) =>
      prev.map((p) => (p.id === purchaseId ? { ...p, useConfirmed: true } : p))
    );
    setMedications((prev) => [
      {
        id: `MEDSTMT-FROM-${purchaseId}`,
        patientId: target.patientId,
        brandName: target.printedName,
        genericIngredients: target.ingredientsSummary,
        strength: target.packSize,
        dosage: "Patient-confirmed intake from receipt",
        tier: "confirmed_use",
        startDate: today,
        prescriber: "Patient reported (from pharmacy receipt)",
        sourceRef: target.receiptRef,
      },
      ...prev,
    ]);
  };

  const addSymptom = async (item: Omit<SymptomLog, "id">) => {
    const id = `SYM-${Date.now()}`;
    if (isLiveToken(session.accessToken)) {
      try {
        const saved = await fetch(`${API_BASE}/v1/patients/${item.patientId}/records`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${session.accessToken}`,
          },
          body: JSON.stringify({
            kind: "Observation",
            day: item.onsetDate,
            value: `${item.symptom} (${item.severity}): ${item.notes || "patient reported"}`,
            status: item.status,
            evidence: `patient-symptom-log:${id}`,
          }),
        });
        if (!saved.ok) throw new Error();
      } catch {
        setError("Could not save this change. Please retry."); return;
      }
    }
    setSymptoms((prev) => [{ ...item, id }, ...prev]);
    setTimeline((prev) => [
      {
        id: `EVT-${id}`,
        patientId: item.patientId,
        eventDate: item.onsetDate,
        ingestedAt: new Date().toISOString(),
        hospital: "Patient Self-Report",
        doctor: "Patient Log",
        category: "symptom",
        title: `${item.symptom} (${item.severity})`,
        summary: item.notes,
        sourceRef: id,
        sourceExcerpt: `Patient logged symptom '${item.symptom}' onset ${item.onsetDate}: ${item.notes}`,
        verificationState: "patient_reported",
      },
      ...prev,
    ]);
  };

  const updateSymptom = (id: string, patch: Partial<SymptomLog>) => {
    setSymptoms((prev) => prev.map((s) => (s.id === id ? { ...s, ...patch } : s)));
  };

  const addUploadJob = (filename: string, docType: UploadJob["docType"]) => {
    const job: UploadJob = {
      id: `JOB-${Date.now()}`,
      patientId: activeProfileId,
      filename,
      docType,
      uploadedAt: new Date().toLocaleString(),
      state: "Review",
      sourcePreviewText: `Uploaded synthetic document: ${filename}\nType: ${docType}\nStatus: OCR & MedGemma Q4_K_M extraction completed; awaiting human review before FHIR commit.`,
      candidates: [
        {
          id: "c1",
          label: "Document Source",
          value: filename,
          rawText: filename,
          status: "extracted",
          confidence: 0.96,
          decision: "pending",
        },
        {
          id: "c2",
          label: "Primary Clinical Entity",
          value: docType === "lab_report" ? "HbA1c 7.6 %" : "Tab. Envas 5 mg OD",
          rawText: docType === "lab_report" ? "HbA1c: 7.6%" : "Tab. Envas 5mg 1-0-0",
          status: "extracted",
          confidence: 0.93,
          decision: "pending",
        },
      ],
    };
    setUploadJobs((prev) => [job, ...prev]);
  };

  const uploadDocumentFile = async (file: File, docType: UploadJob["docType"]) => {
    if (isLiveToken(session.accessToken)) {
      try {
        const res = await fetch(
          `${API_BASE}/v1/patients/${activeProfileId}/documents?consent=true`,
          {
            method: "POST",
            headers: {
              "Content-Type": file.type || "application/pdf",
              Authorization: `Bearer ${session.accessToken}`,
            },
            body: await file.arrayBuffer(),
          }
        );
        if (res.ok) {
          const created = (await res.json()) as { id: string; state: string; revision: number };
          const requestId = generation.current;
          for (let attempt = 0; attempt < 31; attempt++) {
          if (attempt) await new Promise(resolve => setTimeout(resolve, 2000));
          if (requestId !== generation.current) return;
          const poll = await fetch(`${API_BASE}/v1/jobs/${created.id}`, {
            headers: { Authorization: `Bearer ${session.accessToken}` },
          });
          if (!poll.ok) throw new Error();
          const detail = poll.ok
            ? ((await poll.json()) as {
                id: string;
                state: string;
                revision: number;
                candidates?: Array<{
                  kind: string;
                  confidence: number;
                  raw_text: string;
                  fields: Record<string, unknown>;
                  missing?: string[];
                }>;
              })
            : { ...created, candidates: [] };
          const liveJob: UploadJob = {
            id: created.id,
            patientId: activeProfileId,
            filename: file.name,
            docType,
            uploadedAt: new Date().toLocaleString(),
            state: detail.state === "review" ? "Review" : "Queued",
            backendRevision: detail.revision,
            isLiveBackendJob: true,
            sourcePreviewText: `Live PostgreSQL Vault Upload: ${file.name} (${file.type})\nJob ID: ${created.id} · State: ${detail.state}`,
            candidates: (detail.candidates || []).map((c, idx) => ({
              id: String(idx),
              label: c.kind === "Observation" && c.fields?.unit ? String(c.fields.name || c.kind) + " (" + c.fields.unit + ")" : c.kind,
              value: String(
                c.fields?.value ?? c.fields?.name ?? c.fields?.product_as_printed ?? c.raw_text ?? ""
              ),
              unit: c.kind === "Observation" && c.fields?.unit ? String(c.fields.unit) : undefined,
              rawText: c.raw_text || "",
              status: c.confidence < 0.8 ? "uncertain" : "extracted",
              confidence: c.confidence,
              decision: "pending",
              reviewNote: c.missing?.length ? `Missing: ${c.missing.join(", ")}` : undefined,
            })),
          };
          if (requestId !== generation.current) return;
          if (detail.state === "failed") { setError("Extraction failed. Check the source file."); return; }
          setUploadJobs((prev) => [liveJob, ...prev.filter(j => j.id !== liveJob.id)]);
          if (detail.state !== "queued") return;
          }
          setError("Still processing. Select the same file again to refresh its status."); return;
        }
      } catch {
        setError("Upload failed. Please retry."); return;
      }
    }
    if (!DEMO) { setError("Upload unavailable."); return; }
    addUploadJob(file.name, docType);
  };

  const updateCandidateDecision = (
    jobId: string,
    fieldId: string,
    decision: "accepted" | "rejected",
    editedValue?: string
  ) => {
    setUploadJobs((prev) =>
      prev.map((j) =>
        j.id !== jobId
          ? j
          : {
              ...j,
              candidates: j.candidates.map((c) =>
                c.id !== fieldId
                  ? c
                  : {
                      ...c,
                      decision,
                      edited: c.edited || editedValue !== undefined,
                      value: editedValue !== undefined ? editedValue : c.value,
                    }
              ),
            }
      )
    );
  };

  const commitReviewJob = async (jobId: string, eventDay?: string) => {
    const job = uploadJobs.find((j) => j.id === jobId);
    if (!job) return;
    const accepted = job.candidates.filter((c) => c.decision === "accepted");
    if (job.isLiveBackendJob && isLiveToken(session.accessToken) && job.backendRevision) {
      try {
        if (accepted.some(c => c.edited && c.unit && (!c.value.trim() || !Number.isFinite(Number(c.value))))) {
          setError("Enter a finite numeric result."); return;
        }
        if (job.candidates.some(c => c.decision === "pending") || (accepted.length && !eventDay)) {
          setError("Confirm the event date and decide every candidate."); return;
        }
        const saved = await fetch(`${API_BASE}/v1/jobs/${job.id}/review`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${session.accessToken}`,
          },
          body: JSON.stringify({
            revision: job.backendRevision,
            decisions: job.candidates.map((c, idx) => ({
              index: idx,
              accept: c.decision === "accepted",
              day: c.decision === "accepted" ? eventDay : null,
              corrected_text: c.decision === "accepted" && c.edited && !c.unit ? c.value : null,
              corrected_value: c.decision === "accepted" && c.edited && c.unit ? Number(c.value) : null,
            })),
          }),
        });
        await refreshFromBackend(job.patientId);
        if (!saved.ok) throw new Error();
      } catch {
        setError("Could not save this change. Please retry."); return;
      }
    }
    setUploadJobs((prev) =>
      prev.map((j) =>
        j.id === jobId
          ? { ...j, state: accepted.length > 0 ? "Accepted" : "Rejected" }
          : j
      )
    );
    if (job.isLiveBackendJob) return;
    if (accepted.length > 0) {
      setTimeline((prev) => [
        {
          id: `EVT-COMMIT-${jobId}`,
          patientId: job.patientId,
          eventDate: new Date().toISOString().slice(0, 10),
          ingestedAt: new Date().toISOString(),
          hospital: "Reviewed Patient Upload",
          doctor: "Human-Confirmed Extraction",
          category: "encounter",
          title: `Committed ${accepted.length} verified field(s) from ${job.filename}`,
          summary: accepted.map((a) => `${a.label}: ${a.value}`).join(" · "),
          sourceRef: job.id,
          sourceExcerpt: job.sourcePreviewText,
          verificationState: "verified",
        },
        ...prev,
      ]);
    }
  };

  const toggleConsent = (grantId: string) => {
    setConsents((prev) =>
      prev.map((g) =>
        g.id === grantId
          ? { ...g, status: g.status === "active" ? "revoked" : "active" }
          : g
      )
    );
  };

  const grantClinicianAccess = (doctorLabel: string, purpose: string) => {
    setConsents((prev) => [
      {
        id: `GRT-${Date.now()}`,
        patientId: activeProfileId,
        granteeName: doctorLabel,
        granteeRole: "clinician",
        scope: ["timeline:read", "medications:read", "labs:read", "brief:read"],
        purpose,
        grantedAt: new Date().toLocaleString(),
        expiresAt: "14 days from grant",
        status: "active",
      },
      ...prev,
    ]);
  };

  const addClinicianCorrection = async (note: string) => {
    const author = session.doctorName || "Dr. Rajesh Sharma (KMC-48219)";
    if (isLiveToken(session.accessToken)) {
      try {
        const saved = await fetch(`${API_BASE}/v1/patients/${activeProfileId}/records`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${session.accessToken}`,
          },
          body: JSON.stringify({
            kind: "Encounter",
            day: new Date().toISOString().slice(0, 10),
            value: `Clinician Correction (${author}): ${note}`,
            status: "finished",
            evidence: `clinician-correction:${author}`,
          }),
        });
        await refreshFromBackend(activeProfileId);
        if (!saved.ok) throw new Error();
      } catch {
        setError("Could not save this change. Please retry."); return;
      }
    }
    setCorrectionsLog((prev) => [
      {
        id: `CORR-${Date.now()}`,
        date: new Date().toLocaleString(),
        note,
        author,
      },
      ...prev,
    ]);
  };

  return (
    <AppContext.Provider
      value={{
        session,
        backendMode,
        liveIpsMarkdown,
        refreshFromBackend,
        loginAsPatient,
        loginAsClinician,
        logout,
        profiles,
        activeProfileId,
        activeProfile,
        setActiveProfileId,
        addDependentProfile,
        updateProfile,
        verifyContact,
        timeline,
        medications,
        purchases,
        confirmPurchaseUse,
        symptoms,
        addSymptom,
        updateSymptom,
        uploadJobs,
        addUploadJob,
        uploadDocumentFile,
        updateCandidateDecision,
        commitReviewJob,
        consents,
        toggleConsent,
        grantClinicianAccess,
        correctionsLog,
        addClinicianCorrection,
      }}
    >
      {error && <div role="alert" className="bg-rose-100 p-3 text-rose-900">{error}</div>}
      <React.Fragment key={activeProfileId}>{children}</React.Fragment>
    </AppContext.Provider>
  );
}

export function useAppState(): AppContextValue {
  const ctx = useContext(AppContext);
  if (!ctx) throw new Error("useAppState must be used inside AppStateProvider");
  return ctx;
}
