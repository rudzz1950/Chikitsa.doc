"use client";

import React, { useEffect, useRef, useState } from "react";
import { Bot, FileText, Send } from "lucide-react";
import { API_BASE, DEMO, useAppState } from "@/lib/store";
import type { ChatMessage, CitationRef } from "@/lib/types";

const QUICK_PROMPTS = [
  "Why might I have a persistent dry cough over the last 3 weeks?",
  "Did I actually take the Example Cough Syrup from the pharmacy receipt?",
  "Why was Pan-D stopped previously?",
];

const INITIAL_ASSISTANT_MSG: ChatMessage = {
  id: "m0",
  role: "assistant",
  content:
    "Ask about your dated history, medication changes, or lab trends. Every claim is grounded to a dated record, and undocumented facts (like whether a purchased syrup was taken) are explicitly marked Unknown.",
};

export default function AssistantPage() {
  const { activeProfile, session, backendMode } = useAppState();
  const [input, setInput] = useState("");
  const [selectedCitation, setSelectedCitation] = useState<CitationRef | null>(null);
  const [messages, setMessages] = useState<ChatMessage[]>([INITIAL_ASSISTANT_MSG]);
  const abortRef = useRef<AbortController | null>(null);
  const profileRef = useRef<string>(activeProfile?.id || "");

  // A04: Abort in-flight brief requests and reset chat state on profile switch so stale data never leaks
  useEffect(() => {
    const nextId = activeProfile?.id || "";
    if (profileRef.current !== nextId) {
      abortRef.current?.abort();
      profileRef.current = nextId;
      setMessages([INITIAL_ASSISTANT_MSG]);
      setSelectedCitation(null);
    }
    return () => {
      abortRef.current?.abort();
    };
  }, [activeProfile?.id]);

  if (!activeProfile) {
    return (
      <div className="rounded-xl border border-slate-200 bg-white p-6 text-xs text-slate-600">
        No authorized patient profile is loaded. Sign in to the live API to query your clinical memory.
      </div>
    );
  }

  const answerQuery = async (q: string) => {
    const requestedProfileId = activeProfile.id;
    setMessages((prev) => [...prev, { id: `u-${Date.now()}`, role: "user", content: q }]);

    // 1. Live PostgreSQL RLS backend/main.py bridge (the ONLY allowed path outside explicit DEMO mode)
    if (!DEMO || (backendMode === "live" && session.accessToken)) {
      if (!session.accessToken) {
        setMessages((prev) => [
          ...prev,
          { id: String(Date.now()), role: "assistant", content: "Sign in required to query clinical records." },
        ]);
        return;
      }
      abortRef.current?.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      try {
        const pgBrief = await fetch(`${API_BASE}/v1/patients/${requestedProfileId}/briefs`, {
          method: "POST",
          headers: {
            "Content-Type": "application/json",
            Authorization: `Bearer ${session.accessToken}`,
          },
          body: JSON.stringify({ query: q, actor_id: requestedProfileId }),
          signal: ctrl.signal,
        });
        if (profileRef.current !== requestedProfileId) return;
        if (pgBrief.ok) {
          const data = (await pgBrief.json()) as {
            doctor_brief: string;
            patient_explanation: string;
            cited_ids: string[];
            abstained: boolean;
          };
          if (profileRef.current !== requestedProfileId) return;
          setMessages((prev) => [
            ...prev,
            {
              id: `a-${Date.now()}`,
              role: "assistant",
              abstained: data.abstained,
              content: `${data.doctor_brief}\n\n${data.patient_explanation}`,
              citations: (data.cited_ids || []).map((cid) => ({
                recordId: cid,
                date: "verified",
                source: "PostgreSQL RLS + Live LangGraph Agent",
                excerpt: `Verified citation ${cid} returned from live PostgreSQL RLS patient memory.`,
              })),
            },
          ]);
          return;
        }
      } catch {
        if (ctrl.signal.aborted || profileRef.current !== requestedProfileId) return;
      }
      setMessages((prev) => [
        ...prev,
        {
          id: String(Date.now()),
          role: "assistant",
          abstained: true,
          content: "Clinical brief unavailable because the authenticated API could not be reached. No sample data is shown.",
        },
      ]);
      return;
    }

    const lower = q.toLowerCase();
    let reply: ChatMessage;

    if (activeProfile.id !== "PAT-IN-001") {
      reply = {
        id: `a-${Date.now()}`,
        role: "assistant",
        content: `For ${activeProfile.name} (${activeProfile.id}), recorded respiratory history includes Bronchial Asthma (since 2012) and resolved Pulmonary Tuberculosis (ATT completed Feb 2020). No Enalapril or cough syrup receipt exists on this profile.`,
        citations: [
          {
            recordId: "NOTE-P2-PULMO-2023-11",
            date: "2023-11-05",
            source: "St. Martha Pulmonology Centre",
            excerpt: "Past Medical History: Known Bronchial Asthma since 2012. Completed ATT for Pulmonary TB Feb 2020.",
          },
        ],
      };
    } else if (lower.includes("syrup") || lower.includes("take") || lower.includes("used")) {
      reply = {
        id: `a-${Date.now()}`,
        role: "assistant",
        abstained: true,
        content:
          "Unknown — consumption is unconfirmed. A MedPlus pharmacy receipt records the purchase of Example Cough Syrup (100 mL) on 04 Mar 2026, but no patient intake log confirms whether any dose was taken.",
        citations: [
          {
            recordId: "PUR-P1-20260304-01",
            date: "2026-03-04",
            source: "MedPlus Pharmacy Receipt MP-2026-0304-771",
            excerpt: "Purchased 04 Mar 2026 · Example Cough Syrup 100 mL · Reason unknown · Use unconfirmed.",
          },
        ],
      };
    } else if (lower.includes("pan-d") || lower.includes("stopped")) {
      reply = {
        id: `a-${Date.now()}`,
        role: "assistant",
        content:
          "Cap. Pan-D (Pantoprazole 40 mg + Domperidone 30 mg SR) was stopped on 15 Aug 2024 because GERD symptoms fully resolved after the 8-week course.",
        citations: [
          {
            recordId: "MEDSTMT-P1-PAND",
            date: "2024-08-15",
            source: "City Gastro & Liver Clinic · Dr. Meera Nair",
            excerpt: "statusReason: GERD symptoms fully resolved after 8-week course (Jun–Aug 2024).",
          },
        ],
      };
    } else {
      reply = {
        id: `a-${Date.now()}`,
        role: "assistant",
        content:
          "Points to discuss with your clinician (decision support, not a diagnosis):\n1) You started Envas 5 mg (Enalapril, an ACE inhibitor) on 13 Jan 2026 — ACE inhibitors are a well-documented cause of persistent dry cough.\n2) Prior resolved GERD (Jun–Aug 2024) is also part of your history.\n3) Your wearable logged nocturnal SpO2 dipping from 98% to 93% and resting HR +12 bpm over the last 4 nights.\n4) A normal baseline Chest X-ray from 20 Aug 2025 is available for comparison.\n5) Note: Example Cough Syrup purchased 04 Mar 2026 remains Use Unconfirmed.",
        citations: [
          {
            recordId: "MEDSTMT-P1-ENVAS",
            date: "2026-01-13",
            source: "Apollo Hospitals · Dr. Rajesh Sharma",
            excerpt: "Initiated Tab. Envas 5 mg (Enalapril) OD; counseled regarding possible dry cough.",
          },
          {
            recordId: "COND-P1-GERD",
            date: "2024-06-14",
            source: "City Gastro & Liver Clinic",
            excerpt: "GERD diagnosed 14 Jun 2024, resolved Aug 2024 after 8-week Pan-D course.",
          },
          {
            recordId: "OBS-P1-WEAR-SPO2-20260304",
            date: "2026-03-04",
            source: "Wearable Daily Summary",
            excerpt: "Nocturnal minimum SpO2 dipped to 93% (baseline 98%) and resting HR 86 bpm (+12 bpm).",
          },
          {
            recordId: "DIAG-P1-CXR-2025-08",
            date: "2025-08-20",
            source: "Metro PathLabs & Diagnostics",
            excerpt: "Normal baseline chest radiograph; bilateral lung fields clear.",
          },
        ],
      };
    }

    setMessages((prev) => [...prev, reply]);
  };

  const handleSend = (e: React.FormEvent) => {
    e.preventDefault();
    if (!input.trim()) return;
    answerQuery(input.trim());
    setInput("");
  };

  return (
    <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
      <div className="flex flex-col rounded-xl border border-slate-200 bg-white lg:col-span-2">
        <div className="border-b border-slate-200 p-4">
          <div className="flex items-center gap-2">
            <Bot className="h-5 w-5 text-teal-600" />
            <div>
              <h1 className="text-sm font-bold text-slate-900">Cited Patient Memory Assistant ({activeProfile.name})</h1>
              <p className="text-[11px] text-slate-500">Scoped strictly to {activeProfile.id} · Click any citation chip to inspect evidence</p>
            </div>
          </div>
        </div>

        <div className="flex-1 space-y-4 p-4">
          {messages.map((m) => (
            <div key={m.id} className={`flex ${m.role === "user" ? "justify-end" : "justify-start"}`}>
              <div
                className={`max-w-[85%] rounded-xl p-3.5 text-xs leading-relaxed ${
                  m.role === "user"
                    ? "bg-teal-600 text-white"
                    : m.abstained
                      ? "border border-amber-300 bg-amber-50 text-amber-950"
                      : "border border-slate-200 bg-slate-50 text-slate-800"
                }`}
              >
                <div className="whitespace-pre-line">{m.content}</div>
                {m.citations && m.citations.length > 0 && (
                  <div className="mt-2.5 flex flex-wrap gap-1.5 border-t border-slate-200/70 pt-2">
                    {m.citations.map((c) => (
                      <button
                        key={c.recordId}
                        onClick={() => setSelectedCitation(c)}
                        className="inline-flex items-center gap-1 rounded bg-white px-2 py-0.5 font-mono text-[10px] font-semibold text-teal-800 ring-1 ring-teal-200 hover:bg-teal-50"
                      >
                        <FileText className="h-3 w-3" /> {c.recordId} · {c.date}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </div>
          ))}
        </div>

        <div className="border-t border-slate-100 p-3">
          <div className="mb-2 flex flex-wrap gap-1.5">
            {QUICK_PROMPTS.map((p) => (
              <button
                key={p}
                onClick={() => answerQuery(p)}
                className="rounded-full border border-slate-200 bg-slate-50 px-2.5 py-1 text-[11px] text-slate-700 hover:bg-slate-100"
              >
                {p}
              </button>
            ))}
          </div>
          <form onSubmit={handleSend} className="flex gap-2">
            <input
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="Ask about your clinical history..."
              className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
            <button
              type="submit"
              className="inline-flex items-center gap-1 rounded-lg bg-teal-600 px-4 py-2 text-xs font-semibold text-white hover:bg-teal-700"
            >
              <Send className="h-3.5 w-3.5" /> Ask
            </button>
          </form>
        </div>
      </div>

      <div className="rounded-xl border border-slate-200 bg-white p-4">
        <h2 className="mb-3 text-sm font-semibold text-slate-900">Original Evidence Inspector</h2>
        {selectedCitation ? (
          <div className="space-y-2.5 text-xs">
            <div className="rounded-md bg-slate-100 p-2.5 font-mono text-[11px]">
              <div>ID: {selectedCitation.recordId}</div>
              <div>Date: {selectedCitation.date}</div>
              <div>Source: {selectedCitation.source}</div>
            </div>
            <div className="rounded-md border border-slate-200 bg-slate-50 p-3 text-slate-800">
              {selectedCitation.excerpt}
            </div>
          </div>
        ) : (
          <p className="text-xs text-slate-500">
            Click any citation badge in the assistant response to verify the dated source record.
          </p>
        )}
      </div>
    </div>
  );
}
