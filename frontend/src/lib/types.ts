export interface PatientProfile {
  id: string;
  name: string;
  birthDate: string;
  gender: "male" | "female" | "other";
  bloodGroup: string;
  phone: string;
  phoneVerified: boolean;
  email: string;
  emailVerified: boolean;
  abhaId?: string;
  emergencyContact: string;
  address: string;
  cohortCaseId?: string;
}

export interface TimelineEvent {
  id: string;
  patientId: string;
  eventDate: string;
  ingestedAt: string;
  hospital: string;
  doctor: string;
  category: "encounter" | "condition" | "medication" | "lab" | "imaging" | "purchase" | "symptom";
  title: string;
  summary: string;
  sourceRef: string;
  sourceExcerpt: string;
  verificationState: "verified" | "unconfirmed" | "patient_reported";
}

export interface MedicationItem {
  id: string;
  patientId: string;
  brandName: string;
  genericIngredients: string;
  strength: string;
  dosage: string;
  tier: "prescribed" | "dispensed" | "confirmed_use" | "stopped";
  startDate: string;
  endDate?: string;
  stopReason?: string;
  prescriber: string;
  sourceRef: string;
}

export interface PurchaseItem {
  id: string;
  patientId: string;
  purchasedAt: string;
  pharmacy: string;
  receiptRef: string;
  printedName: string;
  ingredientsSummary: string;
  packSize: string;
  useConfirmed: boolean;
  linkedSymptom?: string;
  sharedIngredientWarning?: string;
}

export interface LabPoint {
  date: string;
  value: number | null; // null represents an explicit missing interval
  unit: string;
  refRange: string;
  sourceRef: string;
}

export interface SymptomLog {
  id: string;
  patientId: string;
  symptom: string;
  onsetDate: string;
  severity: "mild" | "moderate" | "severe";
  status: "active" | "resolved";
  notes: string;
  linkedPurchaseId?: string;
}

export interface ExtractionCandidateField {
  id: string;
  label: string;
  value: string;
  rawText: string;
  edited?: boolean;
  unit?: string;
  status: "extracted" | "uncertain" | "illegible" | "missing";
  confidence: number;
  decision: "pending" | "accepted" | "rejected";
  reviewNote?: string;
}

export interface UploadJob {
  id: string;
  patientId: string;
  filename: string;
  docType: "opd_prescription" | "lab_report" | "pharmacy_receipt";
  uploadedAt: string;
  state: "Queued" | "Processing" | "Review" | "Accepted" | "Rejected";
  sourcePreviewText: string;
  candidates: ExtractionCandidateField[];
  backendRevision?: number;
  isLiveBackendJob?: boolean;
}

export interface ConsentGrant {
  id: string;
  patientId: string;
  granteeName: string;
  granteeRole: "clinician" | "pharmacy";
  scope: string[];
  purpose: string;
  grantedAt: string;
  expiresAt: string;
  status: "active" | "revoked";
}

export interface CitationRef {
  recordId: string;
  date: string;
  source: string;
  excerpt: string;
}

export interface ChatMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: CitationRef[];
  abstained?: boolean;
}
