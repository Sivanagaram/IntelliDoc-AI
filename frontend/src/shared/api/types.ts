/**
 * Hand-written mirror of docs/architecture/04-api-contracts.md (base /api/v1).
 * snake_case on purpose: these are wire types. Enums come from 03-database-schema.md.
 * Keep in sync with the contract; the coordinator diffs this against /openapi.json.
 */

export type UUID = string;
/** ISO-8601 UTC timestamp. */
export type ISODate = string;

// ---------- Enums (03-database-schema.md) ----------
export const ROLES = ['admin', 'analyst', 'reviewer', 'viewer'] as const;
export type Role = (typeof ROLES)[number];

export const DOCUMENT_STATUSES = ['uploaded', 'queued', 'processing', 'needs_review', 'completed', 'failed'] as const;
export type DocumentStatus = (typeof DOCUMENT_STATUSES)[number];

export const DOC_TYPES = [
  'invoice',
  'contract',
  'bank_statement',
  'id_document',
  'purchase_order',
  'insurance_claim',
  'receipt',
  'letter',
  'other',
] as const;
export type DocType = (typeof DOC_TYPES)[number];

export const JOB_STATUSES = ['queued', 'running', 'succeeded', 'failed', 'cancelled'] as const;
export type JobStatus = (typeof JOB_STATUSES)[number];

export const STAGE_KEYS = ['preprocess', 'ocr', 'classify', 'extract', 'embed_index', 'risk', 'summarize'] as const;
export type StageKey = (typeof STAGE_KEYS)[number];

export const RISK_LEVELS = ['low', 'medium', 'high', 'critical'] as const;
export type RiskLevel = (typeof RISK_LEVELS)[number];

export const FINDING_SOURCES = ['rule', 'anomaly_model', 'text_model', 'llm'] as const;
export type FindingSource = (typeof FINDING_SOURCES)[number];

export const FINDING_STATUSES = ['open', 'confirmed', 'dismissed'] as const;
export type FindingStatus = (typeof FINDING_STATUSES)[number];

export const RISK_CATEGORIES = ['fraud', 'compliance', 'financial', 'pii', 'contractual'] as const;
export type RiskCategory = (typeof RISK_CATEGORIES)[number];

export type ChatRole = 'user' | 'assistant' | 'system';

export const MODEL_TASKS = ['classifier', 'ner', 'anomaly', 'text_risk', 'embedding', 'ocr'] as const;
/** Known tasks; the registry may report others, which the UI still lists. */
export type ModelTask = (typeof MODEL_TASKS)[number] | (string & {});

export const SEARCH_MODES = ['hybrid', 'semantic', 'keyword'] as const;
export type SearchMode = (typeof SEARCH_MODES)[number];

export const REVIEW_REASONS = ['low_class_conf', 'low_field_conf', 'critical_risk'] as const;
export type ReviewReason = (typeof REVIEW_REASONS)[number];

export type LlmProvider = 'gemini' | 'openai';

// ---------- Conventions ----------
export interface Page<T> {
  items: T[];
  next_cursor: string | null;
  total: number;
}

export interface ErrorBody {
  code: string;
  message: string;
  details: Record<string, unknown>;
  request_id: string;
}
export interface ErrorEnvelope {
  error: ErrorBody;
}

/** Normalised 0..1, origin top-left: [x0, y0, x1, y1]. */
export type BBox = [number, number, number, number];

export interface UserRef {
  id: UUID;
  full_name: string;
}

// ---------- 1. Auth & users ----------
export interface TokenPair {
  access_token: string;
  refresh_token: string;
  token_type: 'bearer';
  expires_in: number;
}
export interface RegisterRequest {
  org_name: string;
  full_name: string;
  email: string;
  password: string;
}
export interface LoginRequest {
  email: string;
  password: string;
}
export interface AcceptInvitationRequest {
  token: string;
  full_name: string;
  password: string;
}
export interface UserMe {
  id: UUID;
  email: string;
  full_name: string;
  role: Role;
  org: { id: UUID; name: string; slug: string };
}
/** Not spelled out in 04; assumed from the users table. */
export interface User {
  id: UUID;
  email: string;
  full_name: string;
  role: Role;
  is_active: boolean;
  created_at: ISODate;
  last_login_at?: ISODate | null;
}
export interface UserUpdate {
  role?: Role;
  is_active?: boolean;
  full_name?: string;
}
export interface InvitationCreate {
  email: string;
  role: Role;
}
/** Not spelled out in 04; assumed from the invitations table. */
export interface Invitation {
  id: UUID;
  email: string;
  role: Role;
  expires_at: ISODate;
  accepted_at?: ISODate | null;
  created_at: ISODate;
  /** May be returned once so the admin can share the link (dev, no mailer). */
  token?: string;
}
export interface OrgSettings {
  llm_provider: LlmProvider;
  redact_pii: boolean;
  review_threshold: number;
  retention_days: number;
}
export interface Organization {
  id: UUID;
  name: string;
  slug: string;
  settings: OrgSettings;
  created_at?: ISODate;
}
export interface OrganizationUpdate {
  name?: string;
  settings?: OrgSettings;
}
export interface AuditLog {
  id: UUID;
  actor: UserRef | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  metadata: Record<string, unknown>;
  ip_address: string | null;
  created_at: ISODate;
}

// ---------- 3. Jobs ----------
export interface StageRun {
  stage: StageKey;
  status: JobStatus;
  progress_pct: number;
  message: string | null;
  started_at: ISODate | null;
  finished_at: ISODate | null;
  metrics: Record<string, unknown>;
}
export interface Job {
  id: UUID;
  document_id: UUID;
  status: JobStatus;
  stages: StageRun[];
  attempts: number;
  error: string | null;
  created_at: ISODate;
  finished_at: ISODate | null;
}
export interface JobStatusEvent {
  job_id: UUID;
  status: JobStatus;
  document_status: DocumentStatus;
}
export interface JobDoneEvent {
  job_id: UUID;
  document_status: DocumentStatus;
}

// ---------- 8 (part). Summary ----------
export type SummaryKind = 'executive' | (string & {});
export interface Summary {
  kind: SummaryKind;
  content: string;
  key_points: string[];
  provider: string;
  model: string;
  created_at: ISODate;
}

// ---------- 2. Documents ----------
export interface UploadResult {
  document_id: UUID;
  filename: string;
  status: 'queued' | 'duplicate' | 'rejected';
  job_id?: UUID | null;
  duplicate_of?: UUID | null;
  error?: string | null;
}
export interface UploadResponse {
  items: UploadResult[];
}
export interface DocumentSummary {
  id: UUID;
  filename: string;
  mime_type: string;
  page_count: number | null;
  status: DocumentStatus;
  doc_type: DocType | null;
  classification_confidence: number | null;
  risk_score: number | null;
  risk_level: RiskLevel | null;
  open_findings: number;
  tags: string[];
  uploaded_by: UserRef;
  created_at: ISODate;
  processed_at: ISODate | null;
}
export interface DocumentDetail extends DocumentSummary {
  size_bytes: number;
  sha256: string;
  language: string | null;
  error_message: string | null;
  latest_job: Job | null;
  summary: Summary | null;
}
export interface DocumentUpdate {
  tags?: string[];
  filename?: string;
}
export interface PageInfo {
  page_number: number;
  width_px: number;
  height_px: number;
  has_text_layer: boolean;
  ocr_confidence: number | null;
}
export interface ReprocessRequest {
  stages?: StageKey[];
}
export interface DocumentListParams {
  status?: DocumentStatus;
  doc_type?: DocType;
  risk_level?: RiskLevel;
  tag?: string;
  q?: string;
  from?: string;
  to?: string;
  sort?: string;
  limit?: number;
  cursor?: string;
}

// ---------- 4. OCR ----------
export interface OCRLine {
  text: string;
  bbox: BBox;
  confidence: number;
}
export interface OCRBlock {
  type: 'text' | 'title' | 'table' | 'list' | 'figure';
  bbox: BBox;
  lines: OCRLine[];
}
export interface PageOCR {
  page_number: number;
  engine: string;
  confidence: number;
  blocks: OCRBlock[];
}
export interface DocumentText {
  pages: { page_number: number; text: string }[];
}

// ---------- 5. Extraction & review ----------
export interface Classification {
  doc_type: DocType;
  confidence: number;
  probabilities: Partial<Record<DocType, number>>;
  model_version: string;
  is_manual: boolean;
}
export interface Entity {
  id: UUID;
  label: string;
  text: string;
  normalized: string | null;
  page_number: number | null;
  bbox: BBox | null;
  confidence: number | null;
  is_pii: boolean;
  source: string;
}
export interface EntityCreate {
  label: string;
  text: string;
  page_number: number;
  bbox?: BBox;
}
export type FieldType = 'string' | 'number' | 'date' | 'money' | 'line_items';
export interface FieldSchema {
  key: string;
  label: string;
  type: FieldType;
  required: boolean;
}
export type FieldValue = string | number | Record<string, unknown> | unknown[] | null;
export interface Field {
  key: string;
  value: FieldValue;
  page_number: number | null;
  bbox: BBox | null;
  confidence: number | null;
  is_manual: boolean;
}
export interface DocumentFields {
  doc_type: DocType | null;
  schema: FieldSchema[];
  fields: Field[];
}
export type FieldSchemas = Partial<Record<DocType, FieldSchema[]>>;
export interface ReviewItem {
  document: DocumentSummary;
  reasons: ReviewReason[];
}

// ---------- 6. Risk ----------
export interface Evidence {
  text: string;
  page_number: number | null;
  bbox: BBox | null;
  field_key?: string | null;
  related_document_id?: UUID | null;
}
export interface Finding {
  id: UUID;
  source: FindingSource;
  code: string;
  title: string;
  category: RiskCategory | (string & {});
  severity: RiskLevel;
  score_contribution: number;
  evidence: Evidence[];
  explanation: string | null;
  status: FindingStatus;
  status_note: string | null;
  status_by: UserRef | UUID | null;
  status_at: ISODate | null;
}
/**
 * 04 names this type but does not define it. Assumed: Finding plus a compact document ref
 * (and created_at for sorting). All extra keys are optional so a bare Finding still type-checks.
 */
export interface FindingWithDoc extends Finding {
  document?: { id: UUID; filename: string; doc_type: DocType | null; risk_level?: RiskLevel | null };
  document_id?: UUID;
  created_at?: ISODate;
}
export interface FindingUpdate {
  status: 'confirmed' | 'dismissed';
  note?: string;
}
export interface RiskAssessment {
  id: UUID;
  score: number;
  level: RiskLevel;
  component_scores: { rules: number; anomaly: number; text_model: number };
  findings: Finding[];
  model_versions: Record<string, string>;
  created_at: ISODate;
}
export interface RiskRule {
  id: UUID;
  org_id: UUID | null;
  code: string;
  name: string;
  description: string;
  category: RiskCategory | (string & {});
  applies_to: DocType[];
  severity: RiskLevel;
  weight: number;
  definition: Record<string, unknown>;
  is_enabled: boolean;
}
export type RiskRuleCreate = Omit<RiskRule, 'id' | 'org_id'>;
export interface RuleValidateResponse {
  valid: boolean;
  errors: (string | { message: string; path?: string })[];
}
export interface RuleTestResponse {
  matched: boolean;
  evidence: Evidence[];
}

// ---------- 7. Search ----------
export interface SearchFilters {
  doc_types?: DocType[];
  risk_levels?: RiskLevel[];
  date_from?: string;
  date_to?: string;
  tags?: string[];
  document_ids?: UUID[];
}
export interface SearchRequest {
  query: string;
  mode?: SearchMode;
  k?: number;
  filters?: SearchFilters;
}
export interface SearchHit {
  chunk_id: UUID;
  document: { id: UUID; filename: string; doc_type: DocType | null; risk_level: RiskLevel | null };
  page_number: number | null;
  snippet: string;
  highlights: [number, number][];
  bbox: BBox | null;
  score: number;
  scores: { dense: number | null; keyword: number | null };
}
export interface SearchResponse {
  query: string;
  took_ms: number;
  results: SearchHit[];
}
export interface SimilarResponse {
  items: { document: DocumentSummary; score: number }[];
}
export interface MLModel {
  id: UUID;
  name: string;
  task: ModelTask;
  version: string;
  framework: string;
  /** Arbitrary JSON from training; may be nested (e.g. per_doc_type, per-label metrics). */
  metrics: Record<string, unknown>;
  is_active: boolean;
  activated_at: ISODate | null;
  created_at: ISODate;
}

// ---------- 8. GenAI ----------
export interface Citation {
  index: number;
  chunk_id: UUID;
  document_id: UUID;
  filename: string;
  page_number: number | null;
  snippet: string;
  bbox: BBox | null;
  score: number;
}
export interface ChatSession {
  id: UUID;
  title: string | null;
  document_ids: UUID[];
  created_at: ISODate;
  updated_at: ISODate;
}
export interface ChatMessage {
  id: UUID;
  role: ChatRole;
  content: string;
  citations: Citation[];
  created_at: ISODate;
  /** Not in 04; tolerated if the backend echoes the user's feedback. */
  feedback?: -1 | 1 | null;
}
export interface ChatSessionDetail extends ChatSession {
  messages: ChatMessage[];
}
export interface ChatSessionCreate {
  title?: string;
  document_ids?: UUID[];
}
export interface ChatStreamError {
  code: string;
  message: string;
}

// ---------- 9. Dashboard ----------
export interface Overview {
  documents_total: number;
  processed_today: number;
  needs_review: number;
  failed: number;
  avg_risk_score: number | null;
  by_type: Partial<Record<DocType, number>>;
  by_risk: Partial<Record<RiskLevel, number>>;
}
export interface RiskTrendBucket {
  t: string;
  low: number;
  medium: number;
  high: number;
  critical: number;
}
export interface RiskTrend {
  buckets: RiskTrendBucket[];
}
export interface TopFindings {
  items: { code: string; title: string; count: number; severity: RiskLevel }[];
}
export interface PipelineHealth {
  queue_depth: number;
  failed_24h: number;
  stage_latency: { stage: StageKey; p50_ms: number; p95_ms: number }[];
}

// ---------- 10. System ----------
export interface Health {
  status: string;
  version: string;
}
