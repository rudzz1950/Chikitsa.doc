import { promises as fs } from "node:fs";
import path from "node:path";
import { NextResponse } from "next/server";

/**
 * Server-side synthetic 25-year cohort reader (data/synthetic/case-XXX/history.json).
 * Deliberately excludes questions.json so evaluation answers never enter UI or search state.
 */
export async function GET(
  _req: Request,
  context: { params: Promise<{ caseId: string }> }
) {
  const { caseId } = await context.params;
  if (!/^case-\d{3}$/.test(caseId)) {
    return NextResponse.json({ error: "Invalid synthetic case ID" }, { status: 400 });
  }

  const repoRoot = path.resolve(process.cwd(), "..");
  const caseDir = path.join(repoRoot, "data", "synthetic", caseId);

  try {
    const [historyRaw, purchasesRaw] = await Promise.all([
      fs.readFile(path.join(caseDir, "history.json"), "utf-8"),
      fs.readFile(path.join(caseDir, "purchases.json"), "utf-8"),
    ]);

    const bundle = JSON.parse(historyRaw) as {
      entry?: Array<{ resource?: Record<string, unknown> }>;
    };
    const purchases = JSON.parse(purchasesRaw) as Array<Record<string, unknown>>;

    const resources = (bundle.entry || [])
      .map((e) => e.resource)
      .filter((r): r is Record<string, unknown> => Boolean(r));

    const encounters = resources
      .filter((r) => r.resourceType === "Encounter")
      .map((r) => {
        const period = (r.period as { start?: string } | undefined) || {};
        const reason = Array.isArray(r.reasonCode)
          ? ((r.reasonCode[0] as { text?: string })?.text || "Outpatient consultation")
          : "Outpatient consultation";
        return {
          id: String(r.id || ""),
          date: period.start || "",
          reason,
          status: String(r.status || "finished"),
        };
      })
      .sort((a, b) => b.date.localeCompare(a.date));

    const conditions = resources
      .filter((r) => r.resourceType === "Condition")
      .map((r) => ({
        id: String(r.id || ""),
        text: String((r.code as { text?: string })?.text || "Condition"),
        onset: String(r.onsetDateTime || ""),
      }));

    return NextResponse.json({
      caseId,
      encounterCount: encounters.length,
      conditionCount: conditions.length,
      purchaseCount: purchases.length,
      encounters,
      conditions,
      purchases,
    });
  } catch {
    return NextResponse.json({ error: "Synthetic case not found" }, { status: 404 });
  }
}
