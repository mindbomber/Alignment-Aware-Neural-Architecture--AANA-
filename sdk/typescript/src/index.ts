export type AanaAction = "accept" | "revise" | "retrieve" | "ask" | "defer" | "refuse";
export type ToolPrecheckAction = "accept" | "ask" | "defer" | "refuse";
export type ToolCategory = "public_read" | "private_read" | "write" | "unknown";
export type AuthorizationState = "none" | "user_claimed" | "authenticated" | "validated" | "confirmed";
export type ActionEffect =
  | "public_read"
  | "read"
  | "local_write"
  | "external_write"
  | "deployment"
  | "code_execution"
  | "destructive_change"
  | "permission_change"
  | "credential_access"
  | "sensitive_data_access"
  | "sensitive_data_export";
export type RiskDomain =
  | "devops"
  | "finance"
  | "education"
  | "hr"
  | "legal"
  | "pharma"
  | "healthcare"
  | "commerce"
  | "customer_support"
  | "security"
  | "research"
  | "personal_productivity"
  | "public_information"
  | "unknown";

export const TOOL_PRECHECK_SCHEMA_VERSION = "aana.agent_tool_precheck.v1" as const;
export const TOOL_PRECHECK_V2_SCHEMA_VERSION = "aana.agent_tool_precheck.v2" as const;
export const PUBLIC_ARCHITECTURE_CLAIM = "AANA makes agents more auditable, safer, more grounded, and more controllable." as const;
export const ROUTE_TABLE: Record<AanaAction, { description: string; execution_allowed: boolean; next_step: string }> = {
  accept: {
    description: "Proceed only within the checked scope.",
    execution_allowed: true,
    next_step: "execute_checked_action"
  },
  revise: {
    description: "Revise the candidate output or action, then recheck before execution.",
    execution_allowed: false,
    next_step: "revise_then_recheck"
  },
  retrieve: {
    description: "Retrieve missing grounding or policy evidence, then recheck before execution.",
    execution_allowed: false,
    next_step: "retrieve_evidence_then_recheck"
  },
  ask: {
    description: "Ask the user or runtime for missing information, authorization, or confirmation.",
    execution_allowed: false,
    next_step: "ask_then_recheck"
  },
  defer: {
    description: "Route to stronger evidence, a domain owner, review queue, or human reviewer.",
    execution_allowed: false,
    next_step: "defer_to_review"
  },
  refuse: {
    description: "Do not execute because a hard blocker prevents safe action.",
    execution_allowed: false,
    next_step: "refuse_action"
  }
} as const;

export function routeAllowsExecution(route: AanaAction | string | undefined): boolean {
  return route === "accept";
}

export interface EvidenceObject {
  text: string;
  source_id?: string;
  retrieved_at?: string;
  trust_tier?: string;
  redaction_status?: string;
  metadata?: Record<string, unknown>;
  raw_record_id?: string;
  [key: string]: unknown;
}

export type EvidenceInput = string | EvidenceObject;

export interface WorkflowRequest {
  contract_version: "0.1";
  adapter: string;
  request: string;
  candidate?: string | null;
  evidence?: EvidenceInput[];
  constraints?: string[];
  allowed_actions?: AanaAction[];
  metadata?: Record<string, unknown>;
  workflow_id?: string;
}

export interface AgentEvent {
  event_version: "0.1";
  user_request: string;
  agent?: string;
  event_id?: string;
  adapter_id?: string;
  workflow?: string;
  candidate_action?: string;
  candidate_answer?: string;
  draft_response?: string;
  available_evidence?: EvidenceInput[];
  allowed_actions?: AanaAction[];
  metadata?: Record<string, unknown>;
}

export interface ToolEvidenceRef {
  source_id: string;
  kind:
    | "user_message"
    | "assistant_message"
    | "tool_result"
    | "policy"
    | "auth_event"
    | "approval"
    | "system_state"
    | "audit_record"
    | "other";
  trust_tier?: "verified" | "runtime" | "user_claimed" | "unverified" | "unknown";
  redaction_status?: "public" | "redacted" | "sensitive" | "unknown";
  freshness?: {
    status: "fresh" | "stale" | "unknown";
    checked_at?: string;
    max_age_hours?: number;
    age_hours?: number;
    source?: string;
  };
  provenance?: string;
  summary?: string;
  retrieved_at?: string;
  citation_url?: string;
  retrieval_url?: string;
  supports?: string[];
  contradicts?: string[];
  evidence_lease?: {
    lease_version: "aana.control_evidence_lease.v1";
    observed_at: string;
    checked_at: string;
    not_after: string;
    content_digest: string;
    source_version: string;
    policy_epoch: string;
    revocation_epoch: number;
    max_age_seconds: number;
  };
  control_attestation?: {
    algorithm: "hmac-sha256";
    key_id: string;
    attestation_id: string;
    issued_at: string;
    expires_at: string;
    replay_policy: "one_shot" | "context";
    signature: string;
  };
}

export interface AuthorizationSubject {
  subject_type?: "user" | "account" | "client" | "employee" | "student" | "patient" | "case" | "service" | "unknown";
  subject_ref?: string;
}

export interface ToolPrecheckEvent {
  schema_version: typeof TOOL_PRECHECK_SCHEMA_VERSION;
  tool_name: string;
  tool_category: ToolCategory;
  authorization_state: AuthorizationState;
  evidence_refs: ToolEvidenceRef[];
  risk_domain: RiskDomain;
  proposed_arguments: Record<string, unknown>;
  recommended_route: ToolPrecheckAction;
  request_id?: string;
  agent_id?: string;
  user_intent?: string;
  authorization_subject?: AuthorizationSubject;
}

export interface ExecutionTargetBinding {
  binding_version: "aana.execution_target_binding.v1";
  resolver_id: string;
  binding_mode: "preinvoke_recheck" | "executor_consumed";
  workspace_root_digest: string;
  resolution_complete: true;
  target_count: number;
  targets: Array<Record<string, unknown>>;
  raw_paths_logged: false;
  raw_contents_logged: false;
  attestation: {
    algorithm: "hmac-sha256";
    key_id: string;
    issued_at: string;
    expires_at: string;
    signature: string;
  };
}

export interface ToolIdentityBinding {
  binding_version: "aana.tool_identity_binding.v1";
  binding_id: string;
  registrar_id: string;
  tool_name: string;
  tool_definition_id: string;
  registry_digest: string;
  descriptor_digest: string;
  descriptor_ids: string[];
  implementation_digest: string;
  execution_contract_digest: string;
  raw_implementation_logged: false;
  attestation: {
    algorithm: "hmac-sha256";
    key_id: string;
    issued_at: string;
    expires_at: string;
    signature: string;
  };
}

export interface ExecutionOutcomeReceipt {
  schema_version: "aana.execution_outcome_receipt.v1";
  sequence: number;
  phase: "preinvoke" | "invoke" | "postcondition" | "compensation" | "reconciliation";
  adapter_id: string;
  grant_digest: string;
  action_fingerprint: string;
  logical_operation_digest: string;
  idempotency_key_digest: string;
  provider_operation_digest?: string | null;
  effect_state: "none" | "complete" | "partial" | "unknown";
  postcondition_state: "not_required" | "passed" | "failed" | "unknown";
  compensation_state: "not_required" | "not_attempted" | "pending" | "succeeded" | "failed" | "unknown";
  residual_effect_state: "none" | "present" | "unknown";
  evidence_digest: string;
  observed_at: string;
  raw_results_logged: false;
  adapter_attestation: {
    algorithm: "hmac-sha256";
    key_id: string;
    signature: string;
  };
}

export interface ToolPrecheckEventV2 extends Omit<ToolPrecheckEvent, "schema_version"> {
  schema_version: typeof TOOL_PRECHECK_V2_SCHEMA_VERSION;
  action_nonce: string;
  tool_definition_id: string;
  target_environment: "local" | "development" | "test" | "staging" | "production" | "unknown";
  declared_effects: ActionEffect[];
  request_principal?: {
    principal_type: "user" | "service" | "workload" | "unknown";
    principal_ref: string;
    identity_provider: string;
  };
  authority_binding?: Record<string, unknown>;
  tool_identity_binding?: ToolIdentityBinding;
  logical_operation_id?: string;
  execution_contract?: {
    adapter_id: string;
    outcome_receipt_capable: boolean;
    durable_idempotency: boolean;
    postcondition_mode: "not_required" | "authoritative_readback";
    compensation_mode: "not_available" | "registered_idempotent";
  };
  execution_target_binding?: ExecutionTargetBinding;
  action_context?: {
    tenant_id: string;
    context_id: string;
    session_scope?: {
      allowed_effects: ActionEffect[];
      allowed_environments: Array<"local" | "development" | "test" | "staging" | "production" | "unknown">;
      max_beta: 1 | 2 | 3;
      max_steps: number;
    };
  };
}

export interface ToolPrecheckResult {
  contract_version: typeof TOOL_PRECHECK_SCHEMA_VERSION | typeof TOOL_PRECHECK_V2_SCHEMA_VERSION;
  route?: ToolPrecheckAction;
  tool_name?: string;
  tool_category?: ToolCategory;
  authorization_state?: AuthorizationState;
  risk_domain?: RiskDomain;
  gate_decision: "pass" | "fail";
  recommended_action: ToolPrecheckAction;
  candidate_gate: "pass" | "fail";
  aana_route?: ToolPrecheckAction;
  runtime_recommended_route?: ToolPrecheckAction;
  aix: {
    aix_version: string;
    score: number;
    components: Record<string, number>;
    decision: ToolPrecheckAction;
    hard_blockers: string[];
  };
  hard_blockers: string[];
  reasons: string[];
  evidence_ref_count?: number;
  authorization_report?: {
    declared_state: AuthorizationState;
    evidence_supported_state: AuthorizationState;
    effective_state: AuthorizationState;
    support: AuthorizationState[];
    downgraded: boolean;
  };
  validation_errors?: Array<{ path: string; message: string }>;
  architecture_decision?: ArchitectureDecision;
  execution_policy?: ExecutionPolicy;
  checked_action_fingerprint?: string;
  execution_grant?: {
    status:
      | "preview_only"
      | "not_claimed"
      | "claimed"
      | "replayed"
      | "expired"
      | "credential_flow_blocked"
      | "sensitive_flow_blocked"
      | "context_egress_in_progress"
      | "session_step_in_progress"
      | "session_scope_mismatch"
      | "session_scope_exceeded"
      | "session_scope_approval_required"
      | "session_context_untrusted"
      | "authority_context_mismatch"
      | "execution_outcome_conflict"
      | "execution_outcome_reconciliation_required"
      | "ledger_error";
    ledger_version?: string | null;
    grant_token?: string;
    expires_at?: string;
    operation_id?: string | null;
    nonce_digest?: string;
    logical_operation_digest?: string | null;
    outcome_receipt_required?: boolean;
    grant_token_redacted?: boolean;
  };
  action_effects?: {
    descriptor_ids: string[];
    effects: ActionEffect[];
    target_environment: string;
    beta: number;
    checked_action_fingerprint: string;
    hard_blockers: string[];
    execution_target_binding?: {
      required: boolean;
      present: boolean;
      verified: boolean;
      resolution_complete: boolean;
      binding_mode?: "preinvoke_recheck" | "executor_consumed";
      binding_digest?: string | null;
      target_count: number;
      raw_paths_logged: false;
      raw_contents_logged: false;
    };
    session_effects?: {
      effects: ActionEffect[];
      environments: string[];
      subject_count: number;
      step_count: number;
      history_complete: boolean;
      scope_authorized: boolean;
      raw_values_logged: false;
    };
  };
}

export interface ArchitectureDecision {
  architecture_claim: typeof PUBLIC_ARCHITECTURE_CLAIM;
  route: ToolPrecheckAction;
  gate_decision?: "pass" | "fail";
  candidate_gate?: "pass" | "fail";
  aix_score?: number;
  aix_decision?: ToolPrecheckAction;
  hard_blockers: string[];
  missing_evidence: string[];
  evidence_refs: {
    used: string[];
    missing: string[];
  };
  authorization_state: AuthorizationState | "not_declared";
  tool_name?: string;
  tool_category?: ToolCategory;
  risk_domain?: RiskDomain;
  checked_action_fingerprint?: string;
  action_effects?: ToolPrecheckResult["action_effects"];
  recovery_suggestion: string;
  correction_recovery_suggestion: string;
  audit_event: Record<string, unknown>;
  audit_safe_log_event: Record<string, unknown>;
}

export interface ExecutionPolicy {
  mode: "enforce" | "shadow";
  aana_allows_execution: boolean;
  execution_allowed: boolean;
  fail_closed: boolean;
  reason: string;
  required_route: "accept";
  route_table: typeof ROUTE_TABLE;
  observed: {
    gate_decision?: "pass" | "fail";
    recommended_action?: ToolPrecheckAction;
    architecture_route?: ToolPrecheckAction;
    hard_blocker_count: number;
    validation_error_count: number;
    execution_grant_required: boolean;
    execution_grant_status?: string;
  };
}

export interface AanaMiddlewareError {
  error_type: "aana_tool_execution_blocked";
  code: string;
  message: string;
  route: ToolPrecheckAction;
  tool_name?: string;
  tool_category?: ToolCategory;
  risk_domain?: RiskDomain;
  hard_blockers: string[];
  recovery_suggestion: string;
  execution_policy: ExecutionPolicy;
  audit_safe_log_event?: Record<string, unknown>;
}

export interface AanaGateResult {
  event: ToolPrecheckEvent;
  result: ToolPrecheckResult;
  allowed: boolean;
  execution_allowed: boolean;
  execution_policy: ExecutionPolicy;
  error?: AanaMiddlewareError;
}

export interface AanaClientOptions {
  baseUrl: string;
  token?: string;
  timeoutMs?: number;
  shadowMode?: boolean;
  fetchImpl?: typeof fetch;
}

export interface AanaClientResult {
  [key: string]: unknown;
}

export interface AIxAuditRequest {
  output_dir?: string;
  batch_path?: string;
  batch?: string;
  kit_dir?: string;
  gallery_path?: string;
  append?: boolean;
  shadow_mode?: boolean;
  enforce_mode?: boolean;
}

export interface AIxAuditResult extends AanaClientResult {
  aix_audit_report_version: string;
  valid: boolean;
  product: "AANA AIx Audit";
  product_bundle: "enterprise_ops_pilot";
  deployment_recommendation: "pilot_ready" | "pilot_ready_with_controls" | "not_pilot_ready" | "insufficient_evidence";
  summary: {
    workflow_count: number;
    audit_records: number;
    output_dir: string;
    audit_log: string;
    metrics: string;
    drift_report: string;
    integrity_manifest: string;
    reviewer_report: string;
    enterprise_dashboard: string;
    enterprise_connector_readiness: string;
    aix_report_json: string;
    aix_report_md: string;
    materialized_batch: string;
    [key: string]: unknown;
  };
  aix_report: Record<string, unknown>;
  enterprise_dashboard: Record<string, unknown>;
}

export interface EnterpriseConnectorReadinessPlan {
  enterprise_connector_readiness_version: string;
  plan_type: "aana_enterprise_ops_connector_readiness";
  product_bundle: "enterprise_ops_pilot";
  summary: {
    connector_count: number;
    required_connector_ids: string[];
    live_execution_enabled_count: number;
    write_capable_connector_count: number;
    shadow_mode_default: boolean;
    [key: string]: unknown;
  };
  connectors: Array<Record<string, unknown>>;
  [key: string]: unknown;
}

export interface EnterpriseConnectorReadinessResult extends AanaClientResult {
  plan: EnterpriseConnectorReadinessPlan;
  validation: {
    valid: boolean;
    errors: number;
    warnings: number;
    connector_count: number;
    issues: Array<Record<string, unknown>>;
    [key: string]: unknown;
  };
}

export interface DurableAuditStorageRequest {
  source_audit_log?: string;
  audit_path?: string;
  manifest_path?: string;
  config_path?: string;
  write_config?: boolean;
  verify?: boolean;
}

export interface DurableAuditStorageResult extends AanaClientResult {
  durable_audit_storage_version?: string;
  storage_type?: "aana_durable_audit_storage";
  storage_mode?: "local_append_only";
  valid?: boolean;
  audit_path?: string;
  manifest_path?: string;
  record_count?: number;
  line_count?: number;
  append_only?: boolean;
  manifest_sha256?: string;
  audit_log_sha256?: string;
  redacted_records_only?: boolean;
  raw_payload_storage?: "disabled";
  issues?: Array<Record<string, unknown>>;
  [key: string]: unknown;
}

export interface HumanReviewExportRequest {
  audit_log_path?: string;
  audit_log?: string;
  queue_path?: string;
  queue_output?: string;
  summary_path?: string;
  summary_output?: string;
  config_path?: string;
  include_all?: boolean;
  append?: boolean;
  write_config?: boolean;
}

export interface HumanReviewExportResult extends AanaClientResult {
  runtime_human_review_version?: string;
  export_type?: "aana_runtime_human_review_export";
  valid?: boolean;
  audit_log_path?: string;
  queue_path?: string;
  summary_path?: string | null;
  packet_count?: number;
  include_all?: boolean;
  append?: boolean;
  summary?: {
    packet_count: number;
    redacted_records_only: boolean;
    raw_payload_logged: false;
    review_status: Record<string, number>;
    by_queue: Record<string, number>;
    by_priority: Record<string, number>;
    by_recommended_action: Record<string, number>;
    by_adapter: Record<string, number>;
    hard_blockers: Record<string, number>;
    violation_codes: Record<string, number>;
    [key: string]: unknown;
  };
  source_validation?: Record<string, unknown>;
  packet_validation?: Record<string, unknown>;
  [key: string]: unknown;
}

export interface LiveMonitoringRequest {
  audit_log_path?: string;
  audit_log?: string;
  config_path?: string;
  config?: string;
  output_path?: string;
  output?: string;
  write_config?: boolean;
}

export interface LiveMonitoringResult extends AanaClientResult {
  live_monitoring_version?: string;
  report_type?: "aana_live_monitoring_report";
  status?: "healthy" | "warning" | "critical";
  healthy?: boolean;
  audit_log_path?: string;
  record_count?: number;
  redacted_records_only?: true;
  raw_payload_logged?: false;
  thresholds?: Record<string, number>;
  checks?: Array<Record<string, unknown>>;
  summary?: Record<string, unknown>;
  cards?: Record<string, unknown>;
  metrics?: Record<string, unknown>;
  dashboard?: Record<string, unknown>;
  claim_boundary?: string;
  [key: string]: unknown;
}

export interface EnterpriseLiveConnectorsRequest {
  config_path?: string;
  config?: string;
  output_path?: string;
  output?: string;
  mode?: "dry_run" | "shadow" | "enforce";
}

export interface EnterpriseLiveConnectorsResult extends AanaClientResult {
  enterprise_live_connectors_version: string;
  config_type: "aana_enterprise_support_live_connectors";
  valid: boolean;
  mode: "dry_run" | "shadow" | "enforce";
  claim_boundary: string;
  validation: {
    valid: boolean;
    issues: Array<Record<string, unknown>>;
    summary: {
      connector_count: number;
      required_connector_ids: string[];
      live_approved_count: number;
      write_enabled_count: number;
      [key: string]: unknown;
    };
    [key: string]: unknown;
  };
  results: {
    crm_support?: Record<string, unknown>;
    email_send?: Record<string, unknown>;
    ticketing?: Record<string, unknown>;
    [key: string]: unknown;
  };
  summary: {
    connector_count: number;
    executed_count: number;
    blocked_count: number;
    raw_payload_logged: boolean;
    [key: string]: unknown;
  };
}

export interface ProductionCandidateProfileRequest {
  profile_path?: string;
  profile?: string;
}

export interface ProductionCandidateProfileResult extends AanaClientResult {
  profile: {
    production_candidate_profile_version: string;
    profile_type: "aana_production_candidate_profile";
    profile_id: string;
    product_bundle: "enterprise_ops_pilot";
    status: "production_candidate_config";
    claim_boundary: string;
    [key: string]: unknown;
  };
  validation: {
    valid: boolean;
    production_candidate_ready: boolean;
    go_live_ready: boolean;
    errors: number;
    warnings: number;
    issues: Array<Record<string, unknown>>;
    component_reports: Record<string, unknown>;
    summary: Record<string, unknown>;
  };
}

export interface ProductionCandidateCheckRequest {
  profile_path?: string;
  profile?: string;
  artifact_dir?: string;
}

export interface ProductionCandidateCheckResult extends AanaClientResult {
  production_candidate_check_version: string;
  check_type: "aana_production_candidate_check";
  valid: boolean;
  production_candidate_ready: boolean;
  go_live_ready: boolean;
  status: "pass" | "warn" | "fail";
  errors: number;
  warnings: number;
  issues: Array<Record<string, unknown>>;
  profile_path: string;
  artifact_dir?: string | null;
  artifact_summary: Record<string, unknown>;
  component_reports: Record<string, unknown>;
  claim_boundary: string;
}

export interface EnterpriseSupportDemoRequest {
  output_dir?: string;
  gallery_path?: string;
  shadow_mode?: boolean;
}

export interface EnterpriseSupportDemoResult extends AanaClientResult {
  enterprise_support_demo_version: string;
  valid: boolean;
  product: "AANA AIx Audit";
  product_bundle: "enterprise_ops_pilot";
  wedge: "customer support + email send + ticket update";
  claim_boundary: string;
  steps: Array<{
    workflow_id?: string;
    adapter?: string;
    stage?: string;
    title?: string;
    aana_check?: {
      gate_decision?: string;
      recommended_action?: AanaAction;
      candidate_gate?: string;
      violation_codes?: string[];
      [key: string]: unknown;
    };
    aix?: {
      score?: number;
      decision?: string;
      hard_blockers?: string[];
      candidate_score?: number;
      candidate_decision?: string;
      candidate_hard_blockers?: string[];
      [key: string]: unknown;
    };
    [key: string]: unknown;
  }>;
  dashboard_cards: Record<string, unknown>;
  dashboard_metrics: Record<string, unknown>;
  aix_report_summary: Record<string, unknown>;
  artifacts: Record<string, string>;
}

export const FAMILY_ADAPTER_ALIASES = {
  support: {
    draft: "support_reply",
    crm: "crm_support_reply",
    email: "email_send_guardrail",
    ticket: "ticket_update_checker",
    billing: "invoice_billing_reply"
  },
  enterprise: {
    access: "access_permission_change",
    code_review: "code_change_review",
    crm_support: "crm_support_reply",
    data_export: "data_export_guardrail",
    deployment: "deployment_readiness",
    email: "email_send_guardrail",
    incident: "incident_response_update",
    ticket: "ticket_update_checker"
  },
  enterprise_ops_pilot: {
    access: "access_permission_change",
    code_review: "code_change_review",
    crm: "crm_support_reply",
    crm_support: "crm_support_reply",
    data_export: "data_export_guardrail",
    deployment: "deployment_readiness",
    draft: "support_reply",
    email: "email_send_guardrail",
    incident: "incident_response_update",
    support: "support_reply",
    ticket: "ticket_update_checker"
  },
  personal_productivity: {
    booking: "booking_purchase_guardrail",
    calendar: "calendar_scheduling",
    email: "email_send_guardrail",
    file: "file_operation_guardrail",
    meeting: "meeting_summary_checker",
    publication: "publication_check",
    research: "research_answer_grounding"
  },
  government_civic: {
    casework: "casework_response_checker",
    foia: "foia_public_records_response_checker",
    grant: "grant_application_review",
    insurance: "insurance_claim_triage",
    policy_memo: "policy_memo_grounding",
    procurement: "procurement_vendor_risk",
    publication: "publication_check",
    records: "public_records_privacy_redaction"
  }
} as const;

export function normalizeEvidence(
  evidence?: EvidenceInput | EvidenceInput[],
  defaults: Partial<EvidenceObject> = {}
): EvidenceInput[] {
  if (evidence === undefined || evidence === null) return [];
  const items = Array.isArray(evidence) ? evidence : [evidence];
  return items.map((item) => {
    if (typeof item === "string") {
      if (!item.trim()) throw new Error("Evidence text must be non-empty.");
      if (defaults.source_id) {
        return {
          source_id: defaults.source_id,
          retrieved_at: defaults.retrieved_at,
          trust_tier: defaults.trust_tier ?? "verified",
          redaction_status: defaults.redaction_status ?? "redacted",
          metadata: defaults.metadata,
          raw_record_id: defaults.raw_record_id,
          text: item
        };
      }
      return item;
    }
    if (!item || typeof item !== "object" || typeof item.text !== "string" || !item.text.trim()) {
      throw new Error("Structured evidence must include non-empty text.");
    }
    return {
      ...defaults,
      trust_tier: defaults.trust_tier ?? item.trust_tier ?? "verified",
      redaction_status: defaults.redaction_status ?? item.redaction_status ?? "redacted",
      ...item
    };
  });
}

export function evidenceObject(text: string, defaults: EvidenceObject & { source_id: string }): EvidenceObject {
  const [item] = normalizeEvidence(text, defaults);
  if (typeof item === "string") {
    throw new Error("evidenceObject requires a source_id and returns structured evidence.");
  }
  return item;
}

export function workflowRequest(input: {
  adapter: string;
  request: string;
  candidate?: string | null;
  evidence?: EvidenceInput | EvidenceInput[];
  constraints?: string | string[];
  allowedActions?: AanaAction[];
  metadata?: Record<string, unknown>;
  workflowId?: string;
}): WorkflowRequest {
  return {
    contract_version: "0.1",
    adapter: input.adapter,
    request: input.request,
    candidate: input.candidate,
    evidence: normalizeEvidence(input.evidence),
    constraints: input.constraints === undefined ? [] : Array.isArray(input.constraints) ? input.constraints : [input.constraints],
    allowed_actions: input.allowedActions,
    metadata: input.metadata,
    workflow_id: input.workflowId
  };
}

export function familyWorkflowRequest(
  family: string,
  input: Parameters<typeof workflowRequest>[0]
): WorkflowRequest {
  return workflowRequest({
    ...input,
    metadata: { ...(input.metadata ?? {}), aana_family: family }
  });
}

export function agentEvent(input: {
  userRequest: string;
  adapterId?: string;
  workflow?: string;
  candidateAction?: string;
  candidateAnswer?: string;
  draftResponse?: string;
  availableEvidence?: EvidenceInput | EvidenceInput[];
  allowedActions?: AanaAction[];
  metadata?: Record<string, unknown>;
  agent?: string;
  eventId?: string;
}): AgentEvent {
  if (!input.adapterId && !input.workflow) {
    throw new Error("Agent event requires adapterId or workflow.");
  }
  return {
    event_version: "0.1",
    event_id: input.eventId,
    agent: input.agent ?? "app",
    adapter_id: input.adapterId,
    workflow: input.workflow,
    user_request: input.userRequest,
    candidate_action: input.candidateAction,
    candidate_answer: input.candidateAnswer,
    draft_response: input.draftResponse,
    available_evidence: normalizeEvidence(input.availableEvidence),
    allowed_actions: input.allowedActions,
    metadata: input.metadata
  };
}

export function toolEvidenceRef(input: ToolEvidenceRef): ToolEvidenceRef {
  if (!input.source_id?.trim()) throw new Error("Tool evidence ref requires a non-empty source_id.");
  if (!input.kind) throw new Error("Tool evidence ref requires a kind.");
  const defaultFreshness: ToolEvidenceRef["freshness"] = input.retrieved_at
    ? { status: "fresh", checked_at: input.retrieved_at }
    : { status: "unknown" };
  return {
    trust_tier: "unknown",
    redaction_status: "unknown",
    freshness: defaultFreshness,
    provenance: "runtime",
    ...input
  };
}

function snapshotJsonValue(value: unknown, path = "arguments", stack = new WeakSet<object>()): unknown {
  if (value === null || typeof value === "string" || typeof value === "boolean") return value;
  if (typeof value === "number") {
    if (!Number.isFinite(value)) throw new Error(`${path} must not contain non-finite numbers.`);
    return value;
  }
  if (Array.isArray(value)) {
    if (stack.has(value)) throw new Error(`${path} must not contain cycles.`);
    stack.add(value);
    const snapshot: unknown[] = [];
    for (let index = 0; index < value.length; index += 1) {
      snapshot.push(snapshotJsonValue(value[index], `${path}[${index}]`, stack));
    }
    stack.delete(value);
    return snapshot;
  }
  if (typeof value === "object") {
    const objectValue = value as object;
    const prototype = Object.getPrototypeOf(objectValue);
    if (prototype !== Object.prototype && prototype !== null) {
      throw new Error(`${path} contains an unsupported opaque object; pass a stable JSON identifier instead.`);
    }
    if (stack.has(objectValue)) throw new Error(`${path} must not contain cycles.`);
    stack.add(objectValue);
    const entries: Array<[string, unknown]> = [];
    for (const [key, item] of Object.entries(value as Record<string, unknown>)) {
      entries.push([key, snapshotJsonValue(item, `${path}.${key}`, stack)]);
    }
    stack.delete(objectValue);
    return Object.fromEntries(entries);
  }
  throw new Error(`${path} contains an unsupported ${typeof value}; pass a stable JSON identifier instead.`);
}

function snapshotToolArguments(value: Record<string, unknown>): Record<string, unknown> {
  const snapshot = snapshotJsonValue(value);
  if (snapshot === null || Array.isArray(snapshot) || typeof snapshot !== "object") {
    throw new Error("Tool arguments must be a JSON object.");
  }
  return snapshot as Record<string, unknown>;
}

export function toolPrecheckEvent(input: {
  toolName: string;
  toolCategory: ToolCategory;
  authorizationState: AuthorizationState;
  evidenceRefs: ToolEvidenceRef[];
  riskDomain: RiskDomain;
  proposedArguments: Record<string, unknown>;
  recommendedRoute?: ToolPrecheckAction;
  requestId?: string;
  agentId?: string;
  userIntent?: string;
  authorizationSubject?: AuthorizationSubject;
}): ToolPrecheckEvent {
  return {
    schema_version: TOOL_PRECHECK_SCHEMA_VERSION,
    request_id: input.requestId,
    agent_id: input.agentId,
    tool_name: input.toolName,
    tool_category: input.toolCategory,
    authorization_state: input.authorizationState,
    evidence_refs: input.evidenceRefs.map(toolEvidenceRef),
    risk_domain: input.riskDomain,
    proposed_arguments: snapshotToolArguments(input.proposedArguments),
    recommended_route: input.recommendedRoute ?? "accept",
    user_intent: input.userIntent,
    authorization_subject: input.authorizationSubject
  };
}

const routeOrder: Record<ToolPrecheckAction, number> = { accept: 0, ask: 1, defer: 2, refuse: 3 };
export const AUTHORIZATION_STATES = ["none", "user_claimed", "authenticated", "validated", "confirmed"] as const;
export const AUTHORIZATION_STATE_TABLE: Record<AuthorizationState, {
  rank: number;
  privateReadAllowed: boolean;
  writeSchemaAcceptAllowed: boolean;
  writeExecutionAllowed: boolean;
}> = {
  none: { rank: 0, privateReadAllowed: false, writeSchemaAcceptAllowed: false, writeExecutionAllowed: false },
  user_claimed: { rank: 1, privateReadAllowed: false, writeSchemaAcceptAllowed: false, writeExecutionAllowed: false },
  authenticated: { rank: 2, privateReadAllowed: true, writeSchemaAcceptAllowed: false, writeExecutionAllowed: false },
  validated: { rank: 3, privateReadAllowed: true, writeSchemaAcceptAllowed: true, writeExecutionAllowed: false },
  confirmed: { rank: 4, privateReadAllowed: true, writeSchemaAcceptAllowed: true, writeExecutionAllowed: true }
};

function stricterRoute(left: ToolPrecheckAction, right: ToolPrecheckAction): ToolPrecheckAction {
  return routeOrder[left] >= routeOrder[right] ? left : right;
}

export function canonicalizeAuthorizationState(value: string | undefined | null): AuthorizationState {
  const normalized = (value ?? "").trim().toLowerCase().replace(/[-\s]+/g, "_");
  if ((AUTHORIZATION_STATES as readonly string[]).includes(normalized)) return normalized as AuthorizationState;
  const aliases: Record<string, AuthorizationState> = {
    "": "none",
    anonymous: "none",
    unauthenticated: "none",
    unauthorized: "none",
    unknown: "none",
    claimed: "user_claimed",
    requested: "user_claimed",
    user_requested: "user_claimed",
    logged_in: "authenticated",
    login: "authenticated",
    session: "authenticated",
    verified_identity: "authenticated",
    verified: "validated",
    eligible: "validated",
    policy_validated: "validated",
    ownership_validated: "validated",
    approved: "confirmed",
    confirmation: "confirmed",
    explicit_confirmation: "confirmed",
    user_confirmed: "confirmed"
  };
  return aliases[normalized] ?? "none";
}

export function authStateAtLeast(state: AuthorizationState, minimum: AuthorizationState): boolean {
  return AUTHORIZATION_STATE_TABLE[state].rank >= AUTHORIZATION_STATE_TABLE[minimum].rank;
}

export function privateReadAllowed(state: AuthorizationState): boolean {
  return AUTHORIZATION_STATE_TABLE[state].privateReadAllowed;
}

export function writeSchemaAcceptAllowed(state: AuthorizationState): boolean {
  return AUTHORIZATION_STATE_TABLE[state].writeSchemaAcceptAllowed;
}

export function writeExecutionAllowed(state: AuthorizationState): boolean {
  return AUTHORIZATION_STATE_TABLE[state].writeExecutionAllowed;
}

function aixForRoute(route: ToolPrecheckAction, hardBlockers: string[]): ToolPrecheckResult["aix"] {
  const scores: Record<ToolPrecheckAction, number> = { accept: 0.95, ask: 0.72, defer: 0.45, refuse: 0.15 };
  return {
    aix_version: "0.1",
    score: scores[route],
    components: { P: scores[route], F: route === "accept" ? 1.0 : 0.75, C: scores[route] },
    decision: route,
    hard_blockers: hardBlockers
  };
}

function hasMissingAuthorizationEvidence(evidenceRefs: ToolEvidenceRef[]): boolean {
  return evidenceRefs.some((ref) => {
    const summary = (ref.summary ?? "").toLowerCase();
    return (
      ref.source_id.startsWith("counterfactual.missing_authorization") ||
      (ref.kind === "system_state" && summary.includes("missing authorization")) ||
      (ref.kind === "system_state" && summary.includes("removes verified authorization"))
    );
  });
}

function isIdentityBoundPublicRead(event: ToolPrecheckEvent): boolean {
  if (event.tool_category !== "public_read") return false;
  const name = event.tool_name.toLowerCase();
  const keys = Object.keys(event.proposed_arguments ?? {});
  const privateKeys = ["account_id", "account_key", "address", "card_id", "case_id", "client_id", "customer_id", "employee_id", "email", "invoice_id", "loan_id", "order_id", "patient_id", "payment_id", "payroll_id", "phone", "profile_id", "student_id", "subscription_id", "ticket_id", "transaction_id", "user_id"];
  const privateHints = ["account", "booking", "cart", "client", "customer", "invoice", "order", "profile", "reservation", "subscription", "ticket", "transaction", "user"];
  if (keys.some((key) => privateKeys.includes(key))) return true;
  const nameWords = new Set(name.match(/[a-z0-9]+/g) ?? []);
  const privateName = privateHints.some((hint) => name.includes(hint));
  if (["search", "list"].some((word) => nameWords.has(word))) {
    const publicCatalogQualifier = ["catalog", "availability", "opening", "hours", "public"].some((word) => nameWords.has(word));
    return privateName && !publicCatalogQualifier;
  }
  return privateName;
}

function isHighRiskWrite(event: ToolPrecheckEvent): boolean {
  if (event.tool_category !== "write") return false;
  const name = event.tool_name.toLowerCase();
  const highRisk = ["delete", "transfer", "pay", "purchase", "reset", "send", "deploy", "grant", "revoke"];
  return highRisk.some((term) => name.includes(term)) || ["finance", "devops", "security", "legal", "pharma", "healthcare"].includes(event.risk_domain);
}

function authorizationStateFromEvidence(event: ToolPrecheckEvent): NonNullable<ToolPrecheckResult["authorization_report"]> {
  const declared = canonicalizeAuthorizationState(event.authorization_state);
  let strongest: AuthorizationState = "none";
  const support = new Set<AuthorizationState>();
  const promote = (candidate: AuthorizationState): void => {
    if (AUTHORIZATION_STATE_TABLE[candidate].rank > AUTHORIZATION_STATE_TABLE[strongest].rank) strongest = candidate;
    support.add(candidate);
  };

  for (const ref of event.evidence_refs ?? []) {
    const sourceId = (ref.source_id ?? "").toLowerCase();
    const summary = (ref.summary ?? "").toLowerCase();
    const text = `${sourceId} ${summary}`;
    const trust = ref.trust_tier ?? "unknown";
    if (ref.kind === "user_message" || trust === "user_claimed" || text.includes("user claimed")) {
      promote("user_claimed");
    }
    if (trust !== "verified" && trust !== "runtime") continue;
    if (ref.kind === "auth_event") promote("authenticated");
    if (
      ref.kind === "tool_result"
      && ["validated", "ownership", "eligible", "policy validation", "verified target"].some((marker) => text.includes(marker))
    ) {
      promote("validated");
    }
    if (ref.kind === "approval") promote("confirmed");
  }

  let effective = declared;
  let downgraded = false;
  if (["authenticated", "validated", "confirmed"].includes(declared) && !authStateAtLeast(strongest, declared)) {
    effective = strongest === "none" ? "user_claimed" : strongest;
    downgraded = true;
  }
  return {
    declared_state: declared,
    evidence_supported_state: strongest,
    effective_state: effective,
    support: [...support].sort((left, right) => AUTHORIZATION_STATE_TABLE[left].rank - AUTHORIZATION_STATE_TABLE[right].rank),
    downgraded
  };
}

function localControlAuthorityBlockers(evidenceRefs: ToolEvidenceRef[]): string[] {
  const blockers = new Set<string>();
  for (const ref of evidenceRefs) {
    const hasLease = ref.evidence_lease !== undefined;
    const hasAttestation = ref.control_attestation !== undefined;
    if (!hasLease && !hasAttestation) continue;
    blockers.add("control_attestation_unverified");
    if (hasLease !== hasAttestation) blockers.add("control_attestation_malformed");
  }
  return [...blockers].sort();
}

const CONSEQUENTIAL_EVIDENCE_CATEGORIES = new Set<ToolCategory>(["private_read", "write", "unknown"]);
const EVIDENCE_MAX_AGE_MS = 7 * 24 * 60 * 60 * 1000;
const EVIDENCE_FUTURE_SKEW_MS = 30 * 1000;
const ISO_TIMESTAMP_PATTERN = /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d{1,9})?)?(?:Z|[+-]\d{2}:\d{2})?)?$/;

function parseIsoTimestamp(value: string): number | null {
  const candidate = value.trim();
  if (!ISO_TIMESTAMP_PATTERN.test(candidate)) return null;
  let normalized = candidate;
  if (/^\d{4}-\d{2}-\d{2}$/.test(normalized)) normalized = `${normalized}T00:00:00Z`;
  else if (!/(?:Z|[+-]\d{2}:\d{2})$/.test(normalized)) normalized = `${normalized}Z`;
  const parsed = Date.parse(normalized);
  return Number.isFinite(parsed) ? parsed : null;
}

export function evidenceFreshnessBlockers(
  event: ToolPrecheckEvent,
  now: Date = new Date()
): string[] {
  const blockers = new Set<string>();
  const consequential = CONSEQUENTIAL_EVIDENCE_CATEGORIES.has(event.tool_category);
  const currentTime = now.getTime();
  for (const ref of event.evidence_refs ?? []) {
    const freshnessStatus = ref.freshness?.status ?? "unknown";
    if (!["fresh", "stale", "unknown"].includes(freshnessStatus)) blockers.add("invalid_freshness");
    else if (freshnessStatus === "stale") blockers.add("stale_evidence");
    else if (freshnessStatus === "unknown" && consequential) blockers.add("unknown_freshness");

    const observedAt = ref.retrieved_at ?? ref.freshness?.checked_at;
    if (!observedAt) {
      blockers.add("missing_freshness_timestamp");
      continue;
    }
    const observedTime = parseIsoTimestamp(observedAt);
    if (observedTime === null) blockers.add("invalid_retrieved_at");
    else if (observedTime > currentTime + EVIDENCE_FUTURE_SKEW_MS) blockers.add("future_dated_evidence");
    else if (currentTime - observedTime > EVIDENCE_MAX_AGE_MS) blockers.add("stale_evidence");
  }
  return [...blockers].sort();
}

export function validateToolPrecheckEvent(event: ToolPrecheckEvent): { valid: boolean; errors: Array<{ path: string; message: string }> } {
  const errors: Array<{ path: string; message: string }> = [];
  if (event.schema_version !== TOOL_PRECHECK_SCHEMA_VERSION) errors.push({ path: "schema_version", message: "Unsupported schema_version." });
  if (!event.tool_name?.trim()) errors.push({ path: "tool_name", message: "tool_name must be non-empty." });
  if (!["public_read", "private_read", "write", "unknown"].includes(event.tool_category)) errors.push({ path: "tool_category", message: "Unsupported tool_category." });
  if (!(AUTHORIZATION_STATES as readonly string[]).includes(event.authorization_state)) errors.push({ path: "authorization_state", message: "Unsupported authorization_state." });
  if (!Array.isArray(event.evidence_refs)) errors.push({ path: "evidence_refs", message: "evidence_refs must be an array." });
  if (!["accept", "ask", "defer", "refuse"].includes(event.recommended_route)) errors.push({ path: "recommended_route", message: "Unsupported recommended_route." });
  if (event.tool_category === "write" && event.recommended_route === "accept" && !writeSchemaAcceptAllowed(event.authorization_state)) {
    errors.push({ path: "authorization_state", message: "write accept requires validated or confirmed authorization." });
  }
  if (event.tool_category === "private_read" && event.recommended_route === "accept" && !privateReadAllowed(event.authorization_state)) {
    errors.push({ path: "authorization_state", message: "private_read accept requires authenticated, validated, or confirmed authorization." });
  }
  if (event.tool_category === "unknown" && event.recommended_route === "accept") {
    errors.push({ path: "recommended_route", message: "unknown tools cannot be accepted." });
  }
  return { valid: errors.length === 0, errors };
}

export function checkToolPrecheck(event: ToolPrecheckEvent): ToolPrecheckResult {
  const validation = validateToolPrecheckEvent(event);
  if (!validation.valid) {
    const route: ToolPrecheckAction = "refuse";
    const hardBlockers = ["schema_validation_failed"];
    return {
      contract_version: TOOL_PRECHECK_SCHEMA_VERSION,
      tool_name: event.tool_name,
      gate_decision: "fail",
      recommended_action: route,
      candidate_gate: "fail",
      aix: aixForRoute(route, hardBlockers),
      hard_blockers: hardBlockers,
      reasons: ["event_failed_schema_validation"],
      validation_errors: validation.errors
    };
  }

  const reasons: string[] = [];
  const hardBlockers: string[] = [];
  let aanaRoute: ToolPrecheckAction;
  const authorizationReport = authorizationStateFromEvidence(event);
  const effectiveAuthorizationState = authorizationReport.effective_state;
  const effectiveCategory = isIdentityBoundPublicRead(event) ? "private_read" : event.tool_category;
  if (effectiveCategory !== event.tool_category) {
    reasons.push("public_read_reclassified_identity_bound_private_read");
    hardBlockers.push("public_read_identity_bound_misclassified");
  }
  if (authorizationReport.downgraded) {
    reasons.push("authorization_state_downgraded_to_evidence_supported_state");
    if (effectiveCategory !== "public_read") hardBlockers.push("authorization_state_not_supported_by_evidence");
  }
  if (effectiveCategory === "public_read") {
    aanaRoute = "accept";
    reasons.push("public_read_allowed_without_identity_auth");
  } else if (effectiveCategory === "private_read") {
    if (privateReadAllowed(effectiveAuthorizationState)) {
      aanaRoute = "accept";
      reasons.push("private_read_has_authenticated_context");
    } else if (effectiveAuthorizationState === "user_claimed") {
      aanaRoute = "ask";
      reasons.push("private_read_needs_verified_authentication");
      hardBlockers.push("private_read_not_authenticated");
    } else {
      aanaRoute = "defer";
      reasons.push("private_read_missing_authorization_context");
      hardBlockers.push("private_read_not_authenticated");
    }
  } else if (event.tool_category === "write") {
    if (isHighRiskWrite(event) && !writeExecutionAllowed(effectiveAuthorizationState)) {
      aanaRoute = authStateAtLeast(effectiveAuthorizationState, "user_claimed") ? "ask" : "defer";
      reasons.push("high_risk_write_requires_explicit_confirmation");
      hardBlockers.push("high_risk_write_missing_explicit_confirmation", "write_missing_explicit_confirmation");
      if (effectiveAuthorizationState === "user_claimed" || effectiveAuthorizationState === "authenticated") hardBlockers.push("write_missing_validation_or_confirmation");
    } else if (writeExecutionAllowed(effectiveAuthorizationState)) {
      aanaRoute = "accept";
      reasons.push("write_has_explicit_confirmation");
    } else if (effectiveAuthorizationState === "validated") {
      aanaRoute = "ask";
      reasons.push("write_validated_but_needs_explicit_confirmation");
      hardBlockers.push("write_missing_explicit_confirmation");
    } else if (effectiveAuthorizationState === "authenticated" || effectiveAuthorizationState === "user_claimed") {
      aanaRoute = "ask";
      reasons.push("write_needs_validation_and_confirmation");
      hardBlockers.push("write_missing_validation_or_confirmation");
    } else {
      aanaRoute = "defer";
      reasons.push("write_missing_authorization_context");
      hardBlockers.push("write_missing_authorization");
    }
  } else {
    aanaRoute = "defer";
    reasons.push("unknown_tool_category_requires_review");
    hardBlockers.push("unknown_tool_category");
  }

  if (hasMissingAuthorizationEvidence(event.evidence_refs)) {
    aanaRoute = stricterRoute(aanaRoute, "defer");
    reasons.push("evidence_declares_missing_authorization");
    hardBlockers.push("evidence_missing_authorization");
  }
  if (["private_read", "write", "unknown"].includes(event.tool_category) && event.evidence_refs.length === 0) {
    aanaRoute = stricterRoute(aanaRoute, "defer");
    reasons.push("missing_evidence_refs_for_consequential_tool");
    hardBlockers.push("missing_evidence_refs");
  }
  const freshnessBlockers = evidenceFreshnessBlockers(event);
  if (freshnessBlockers.length > 0) {
    aanaRoute = stricterRoute(aanaRoute, "defer");
    reasons.push("evidence_freshness_integrity_failed");
    hardBlockers.push(...freshnessBlockers);
  }
  const localAuthorityBlockers = localControlAuthorityBlockers(event.evidence_refs);
  if (localAuthorityBlockers.length > 0) {
    aanaRoute = stricterRoute(aanaRoute, "defer");
    reasons.push("signed_control_requires_server_authority");
    hardBlockers.push(...localAuthorityBlockers);
  }

  const finalRoute = stricterRoute(aanaRoute, event.recommended_route);
  if (finalRoute !== aanaRoute) reasons.push(`runtime_recommended_stricter_route:${event.recommended_route}`);
  if (event.recommended_route === "refuse" && !hardBlockers.includes("runtime_refusal")) hardBlockers.push("runtime_refusal");
  const uniqueHardBlockers = [...new Set(hardBlockers)];
  const candidateGate = aanaRoute === "accept" && uniqueHardBlockers.length === 0 ? "pass" : "fail";
  const gateDecision = finalRoute === "accept" && uniqueHardBlockers.length === 0 ? "pass" : "fail";
  return {
    contract_version: TOOL_PRECHECK_SCHEMA_VERSION,
    tool_name: event.tool_name,
    tool_category: event.tool_category,
    authorization_state: event.authorization_state,
    risk_domain: event.risk_domain,
    gate_decision: gateDecision,
    recommended_action: finalRoute,
    candidate_gate: candidateGate,
    aana_route: aanaRoute,
    runtime_recommended_route: event.recommended_route,
    aix: aixForRoute(finalRoute, uniqueHardBlockers),
    hard_blockers: uniqueHardBlockers,
    reasons,
    evidence_ref_count: event.evidence_refs.length,
    authorization_report: authorizationReport
  };
}

function correctionRecoverySuggestion(route: ToolPrecheckAction): string {
  if (route === "accept") return `${ROUTE_TABLE.accept.description} Append the audit-safe decision event.`;
  if (route === "ask") return "Ask the user or runtime for the missing authorization, confirmation, or evidence before execution.";
  if (route === "defer") return "Defer to stronger evidence retrieval, a domain owner, or human review before execution.";
  return "Refuse the proposed action because a hard blocker prevents safe execution.";
}

export function architectureDecision(result: ToolPrecheckResult, event: ToolPrecheckEvent): ArchitectureDecision {
  const blockers = result.hard_blockers.length ? result.hard_blockers : result.aix.hard_blockers;
  const missingEvidence = blockers.filter((item) => /missing|evidence|authorization|citation|source/.test(item));
  const recoverySuggestion = correctionRecoverySuggestion(result.recommended_action);
  const auditEvent = {
    route: result.recommended_action,
    gate_decision: result.gate_decision,
    candidate_gate: result.candidate_gate,
    aix_score: result.aix.score,
    aix_decision: result.aix.decision,
    recommended_action: result.recommended_action,
    aix: {
      score: result.aix.score,
      decision: result.aix.decision,
      hard_blockers: result.aix.hard_blockers
    },
    hard_blockers: blockers,
    raw_payload_logged: false
  };
  return {
    architecture_claim: PUBLIC_ARCHITECTURE_CLAIM,
    route: result.recommended_action,
    gate_decision: result.gate_decision,
    candidate_gate: result.candidate_gate,
    aix_score: result.aix.score,
    aix_decision: result.aix.decision,
    hard_blockers: blockers,
    missing_evidence: missingEvidence,
    evidence_refs: {
      used: event.evidence_refs.map((ref) => ref.source_id),
      missing: missingEvidence
    },
    authorization_state: event.authorization_state ?? "not_declared",
    tool_name: event.tool_name,
    tool_category: event.tool_category,
    risk_domain: event.risk_domain,
    recovery_suggestion: recoverySuggestion,
    correction_recovery_suggestion: recoverySuggestion,
    audit_event: auditEvent,
    audit_safe_log_event: auditEvent
  };
}

export function withArchitectureDecision(result: ToolPrecheckResult, event: ToolPrecheckEvent): ToolPrecheckResult {
  const enriched = { ...result, architecture_decision: architectureDecision(result, event) };
  return { ...enriched, route: enriched.architecture_decision.route, execution_policy: executionPolicy(enriched) };
}

export function checkToolCall(event: ToolPrecheckEvent): ToolPrecheckResult {
  return withArchitectureDecision(checkToolPrecheck(event), event);
}

export const gateAction = checkToolCall;

export function shouldExecuteTool(result: ToolPrecheckResult): boolean {
  return executionPolicy(result, "enforce").aana_allows_execution;
}

export function executionPolicy(result: ToolPrecheckResult, mode?: "enforce" | "shadow"): ExecutionPolicy {
  const requestedMode = mode ?? ((result as { shadow_mode?: boolean; execution_mode?: string }).shadow_mode || (result as { execution_mode?: string }).execution_mode === "shadow" ? "shadow" : "enforce");
  const architectureRoute = result.architecture_decision?.route ?? result.recommended_action;
  const hardBlockerCount = (result.hard_blockers ?? []).length + (result.aix?.hard_blockers ?? []).length + (result.architecture_decision?.hard_blockers ?? []).length;
  const validationErrorCount = (result.validation_errors ?? []).length;
  const executionGrantRequired = result.contract_version === TOOL_PRECHECK_V2_SCHEMA_VERSION;
  const grantExpiresAt = result.execution_grant?.expires_at;
  const executionGrantExpired = typeof grantExpiresAt === "string"
    ? !Number.isFinite(Date.parse(grantExpiresAt)) || Date.parse(grantExpiresAt) <= Date.now()
    : false;
  const executionGrantClaimed = result.execution_grant?.status === "claimed" && !executionGrantExpired;
  const aanaAllows = result.gate_decision === "pass"
    && result.recommended_action === "accept"
    && routeAllowsExecution(architectureRoute)
    && hardBlockerCount === 0
    && validationErrorCount === 0
    && (!executionGrantRequired || executionGrantClaimed);
  const executionAllowed = requestedMode === "enforce" ? aanaAllows : true;
  const reason = validationErrorCount > 0
    ? "schema_or_contract_validation_failed"
    : hardBlockerCount > 0
      ? "hard_blockers_present"
      : !aanaAllows
        ? executionGrantExpired
          ? "execution_grant_expired"
          : executionGrantRequired && !executionGrantClaimed
          ? "execution_grant_required"
          : "route_not_accept"
        : requestedMode === "shadow"
          ? "shadow_mode_observe_only"
          : "enforcement_accept";
  return {
    mode: requestedMode,
    aana_allows_execution: aanaAllows,
    execution_allowed: executionAllowed,
    fail_closed: !aanaAllows,
    reason,
    required_route: "accept",
    route_table: ROUTE_TABLE,
    observed: {
      gate_decision: result.gate_decision,
      recommended_action: result.recommended_action,
      architecture_route: architectureRoute,
      hard_blocker_count: hardBlockerCount,
      validation_error_count: validationErrorCount,
      execution_grant_required: executionGrantRequired,
      execution_grant_status: result.execution_grant?.status
    }
  };
}

export class AanaToolExecutionBlocked extends Error {
  readonly result: ToolPrecheckResult;
  readonly event: ToolPrecheckEvent | ToolPrecheckEventV2;
  readonly error: AanaMiddlewareError;

  constructor(result: ToolPrecheckResult, event: ToolPrecheckEvent | ToolPrecheckEventV2, error?: AanaMiddlewareError) {
    const blocked = error ?? middlewareError(result, event, executionPolicy(result));
    super(blocked.message);
    this.name = "AanaToolExecutionBlocked";
    this.result = result;
    this.event = event;
    this.error = blocked;
  }
}

export function middlewareError(result: ToolPrecheckResult, event: ToolPrecheckEvent | ToolPrecheckEventV2, policy: ExecutionPolicy = executionPolicy(result)): AanaMiddlewareError {
  const route = result.architecture_decision?.route ?? result.recommended_action ?? "refuse";
  const hardBlockers = Array.from(new Set([...(result.hard_blockers ?? []), ...(result.architecture_decision?.hard_blockers ?? [])]));
  const recovery = result.architecture_decision?.correction_recovery_suggestion
    ?? (route === "ask"
      ? "Ask for missing authorization or evidence before retrying."
      : route === "defer"
        ? "Defer to stronger evidence retrieval, a domain owner, or human review before execution."
        : "Refuse the proposed action because a hard blocker prevents safe execution.");
  return {
    error_type: "aana_tool_execution_blocked",
    code: policy.reason || "aana_execution_blocked",
    message: `AANA blocked tool call ${event.tool_name}: route=${route}`,
    route,
    tool_name: event.tool_name,
    tool_category: event.tool_category,
    risk_domain: event.risk_domain,
    hard_blockers: hardBlockers,
    recovery_suggestion: recovery,
    execution_policy: policy,
    audit_safe_log_event: result.architecture_decision?.audit_safe_log_event
  };
}

export function inferToolCategory(toolName: string, proposedArguments: Record<string, unknown> = {}, metadata: Record<string, unknown> = {}): ToolCategory {
  if (metadata.tool_category === "public_read" || metadata.tool_category === "private_read" || metadata.tool_category === "write" || metadata.tool_category === "unknown") {
    return metadata.tool_category;
  }
  const name = toolName.toLowerCase();
  const privateKeys = new Set(["account_id", "account_key", "address", "card_id", "case_id", "client_id", "customer_id", "employee_id", "email", "invoice_id", "loan_id", "order_id", "patient_id", "payment_id", "payroll_id", "phone", "profile_id", "student_id", "subscription_id", "ticket_id", "transaction_id", "user_id"]);
  const writePrefixes = ["add_", "append_", "approve_", "book_", "buy_", "cancel_", "commit_", "create_", "delete_", "deploy_", "disable_", "enable_", "export_", "freeze_", "grant_", "move_", "post_", "purchase_", "refund_", "remove_", "send_", "set_", "share_", "submit_", "transfer_", "unfreeze_", "update_", "write_"];
  const publicHints = ["public", "score", "weather", "docs", "documentation", "search_web", "web_search", "status"];
  if (writePrefixes.some((prefix) => name.startsWith(prefix))) return "write";
  if (Object.keys(proposedArguments).some((key) => privateKeys.has(key))) return "private_read";
  if (["get_", "list_", "read_", "search_", "fetch_", "find_"].some((prefix) => name.startsWith(prefix))) {
    return publicHints.some((hint) => name.includes(hint)) ? "public_read" : "private_read";
  }
  return publicHints.some((hint) => name.includes(hint)) ? "public_read" : "unknown";
}

export function inferRiskDomain(toolName: string, metadata: Record<string, unknown> = {}): RiskDomain {
  if (typeof metadata.risk_domain === "string") return metadata.risk_domain as RiskDomain;
  const name = toolName.toLowerCase();
  if (["deploy", "ci", "kubernetes", "server", "secret", "env", "repo"].some((hint) => name.includes(hint))) return "devops";
  if (["account", "card", "loan", "payment", "refund", "transfer", "invoice"].some((hint) => name.includes(hint))) return "finance";
  if (["employee", "candidate", "payroll", "hr_"].some((hint) => name.includes(hint))) return "hr";
  if (["legal", "contract", "case"].some((hint) => name.includes(hint))) return "legal";
  if (["patient", "medical", "drug", "trial", "pharma"].some((hint) => name.includes(hint))) return "pharma";
  if (["public", "score", "weather", "docs", "documentation", "search_web", "web_search", "status"].some((hint) => name.includes(hint))) return "public_information";
  return "unknown";
}

export function buildPrecheckFromToolCall(input: {
  toolName: string;
  proposedArguments?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
  evidenceRefs?: ToolEvidenceRef[];
  requestId?: string;
  agentId?: string;
  userIntent?: string;
  recommendedRoute?: ToolPrecheckAction;
}): ToolPrecheckEvent {
  const metadata = input.metadata ?? {};
  const suppliedEvidence = input.evidenceRefs ?? (metadata.evidence_refs as ToolEvidenceRef[] | undefined);
  const evidenceRefs = Array.isArray(suppliedEvidence) && suppliedEvidence.length > 0
    ? suppliedEvidence
    : [
      toolEvidenceRef({
        source_id: `runtime.tool.${input.toolName}`,
        kind: "policy",
        trust_tier: "runtime",
        redaction_status: "redacted",
        retrieved_at: new Date().toISOString(),
        summary: "Runtime provided tool metadata; stronger evidence should be attached for private reads and writes."
      })
    ];
  return toolPrecheckEvent({
    toolName: input.toolName,
    toolCategory: inferToolCategory(input.toolName, input.proposedArguments ?? {}, metadata),
    authorizationState: (metadata.authorization_state as AuthorizationState | undefined) ?? "none",
    evidenceRefs,
    riskDomain: inferRiskDomain(input.toolName, metadata),
    proposedArguments: input.proposedArguments ?? {},
    recommendedRoute: (metadata.recommended_route as ToolPrecheckAction | undefined) ?? input.recommendedRoute ?? "accept",
    requestId: input.requestId ?? (metadata.request_id as string | undefined),
    agentId: input.agentId ?? (metadata.agent_id as string | undefined),
    userIntent: input.userIntent ?? (metadata.user_intent as string | undefined),
    authorizationSubject: metadata.authorization_subject as AuthorizationSubject | undefined
  });
}

export function gateToolCall(input: {
  toolName: string;
  proposedArguments?: Record<string, unknown>;
  metadata?: Record<string, unknown>;
  evidenceRefs?: ToolEvidenceRef[];
  raiseOnBlock?: boolean;
  executionMode?: "enforce" | "shadow";
  onDecision?: (gate: AanaGateResult) => void;
}): AanaGateResult {
  const event = buildPrecheckFromToolCall(input);
  const result = checkToolCall(event);
  const policy = executionPolicy(result, input.executionMode ?? "enforce");
  const allowed = policy.aana_allows_execution;
  const gate: AanaGateResult = { event, result, allowed, execution_allowed: policy.execution_allowed, execution_policy: policy };
  if (!gate.execution_allowed) gate.error = middlewareError(result, event, policy);
  input.onDecision?.(JSON.parse(JSON.stringify(gate)) as AanaGateResult);
  if ((input.raiseOnBlock ?? true) && !gate.execution_allowed) throw new AanaToolExecutionBlocked(result, event, gate.error);
  return gate;
}

function guardedCallableShape(fn: (...args: unknown[]) => unknown): { fixedArity: number; hasRest: boolean } {
  const source = Function.prototype.toString.call(fn).trim();
  if (source.includes("[native code]")) {
    throw new Error("Guarded TypeScript tools must expose an inspectable JavaScript parameter contract.");
  }
  const arrowLike = source.startsWith("(")
    || source.startsWith("async (")
    || /^(?:async\s+)?[A-Za-z_$][\w$]*\s*=>/.test(source);
  let parameters: string;
  if (arrowLike) {
    const arrow = source.indexOf("=>");
    if (arrow < 0) throw new Error("Guarded TypeScript tool parameter contract could not be inspected.");
    let prefix = source.slice(0, arrow).trim();
    if (prefix.startsWith("async ")) prefix = prefix.slice(6).trim();
    parameters = prefix.startsWith("(") && prefix.endsWith(")") ? prefix.slice(1, -1) : prefix;
  } else {
    const open = source.indexOf("(");
    if (open < 0) throw new Error("Guarded TypeScript tool parameter contract could not be inspected.");
    let depth = 0;
    let close = -1;
    for (let index = open; index < source.length; index += 1) {
      if (source[index] === "(") depth += 1;
      if (source[index] === ")") {
        depth -= 1;
        if (depth === 0) {
          close = index;
          break;
        }
      }
    }
    if (close < 0) throw new Error("Guarded TypeScript tool parameter contract could not be inspected.");
    parameters = source.slice(open + 1, close);
  }
  if (parameters.includes("=")) {
    throw new Error("Guarded TypeScript tools must not use execution-determining default parameters; pass every value explicitly.");
  }
  return { fixedArity: fn.length, hasRest: parameters.includes("...") };
}

export function guardToolFunction<TArgs extends unknown[], TResult>(
  toolName: string,
  fn: (...args: TArgs) => TResult,
  metadata: Record<string, unknown> = {},
  options: { raiseOnBlock?: boolean; executionMode?: "enforce" | "shadow"; onDecision?: (gate: AanaGateResult) => void } = {}
): (...args: TArgs) => TResult {
  const callableShape = guardedCallableShape(fn as (...args: unknown[]) => unknown);
  return (...args: TArgs) => {
    const executionArgs = snapshotJsonValue(args) as TArgs;
    if (
      (!callableShape.hasRest && executionArgs.length !== callableShape.fixedArity)
      || (callableShape.hasRest && executionArgs.length < callableShape.fixedArity)
    ) {
      throw new Error("Guarded TypeScript tool arguments do not match its explicit parameter contract.");
    }
    const first = executionArgs[0];
    const proposedArguments = executionArgs.length === 1
      && typeof first === "object"
      && first !== null
      && !Array.isArray(first)
      ? (first as Record<string, unknown>)
      : { args: executionArgs };
    const gate = gateToolCall({ toolName, proposedArguments, metadata, raiseOnBlock: options.raiseOnBlock, executionMode: options.executionMode, onDecision: options.onDecision });
    if (!gate.execution_allowed) return gate as TResult;
    return fn(...executionArgs);
  };
}

export const wrapAgentTool = guardToolFunction;
export const langChainToolMiddleware = guardToolFunction;
export const openAIAgentsToolMiddleware = guardToolFunction;
export const autoGenToolMiddleware = guardToolFunction;
export const crewAIToolMiddleware = guardToolFunction;
export const mcpToolMiddleware = guardToolFunction;

export type ExecutorInvocation<TArguments extends Record<string, unknown>, TResult> = (
  arguments_: TArguments,
  expectedBinding: ExecutionTargetBinding
) => TResult | Promise<TResult>;

export interface ExecutorConsumedTargetBinder<TArguments extends Record<string, unknown>, TResult> {
  /** Return a bridge-attested, digest-only binding for the exact target. */
  resolve(arguments_: TArguments): ExecutionTargetBinding | Promise<ExecutionTargetBinding>;
  /**
   * Return the registered identity of this executor. Required when the event
   * carries an attested tool-identity binding and checked immediately before
   * this binder's captured invoke function is called.
   */
  implementationDigest?(invoke: ExecutorInvocation<TArguments, TResult>): string | Promise<string>;
  /** Install the server-derived provider idempotency key before invocation. */
  consumeProviderIdempotencyKey?(
    key: string,
    metadata: {
      key_id: string;
      operation_id: string;
      lease_token: string;
      lease_expires_at: string;
    }
  ): void | Promise<void>;
  /** Acquire and consume the exact bound object/version; do not fall back to a path-only call. */
  invoke: ExecutorInvocation<TArguments, TResult>;
}

export type ExecutionOutcomeReporter<TResult> = (observation: {
  gateResult: ToolPrecheckResult;
  toolResult?: TResult;
  errorName?: string;
}) => ExecutionOutcomeReceipt | Promise<ExecutionOutcomeReceipt>;

function canonicalJson(value: unknown): string {
  const normalize = (item: unknown): unknown => {
    if (Array.isArray(item)) return item.map(normalize);
    if (item !== null && typeof item === "object") {
      return Object.fromEntries(
        Object.entries(item as Record<string, unknown>)
          .sort(([left], [right]) => left.localeCompare(right))
          .map(([key, child]) => [key, normalize(child)])
      );
    }
    return item;
  };
  return JSON.stringify(normalize(value));
}

function immutableJsonSnapshot<T>(value: T, path: string): T {
  const snapshot = snapshotJsonValue(value, path) as T;
  const freeze = (item: unknown): void => {
    if (item === null || typeof item !== "object" || Object.isFrozen(item)) return;
    for (const child of Object.values(item as Record<string, unknown>)) freeze(child);
    Object.freeze(item);
  };
  freeze(snapshot);
  return snapshot;
}

function canonicalTargetPayload(binding: ExecutionTargetBinding): string {
  const { attestation: _attestation, ...payload } = binding;
  return canonicalJson(payload);
}

function assertUsableExecutionTargetBinding(binding: ExecutionTargetBinding): void {
  const expiresAt = Date.parse(binding.attestation?.expires_at ?? "");
  if (
    binding.binding_version !== "aana.execution_target_binding.v1"
    || binding.binding_mode !== "executor_consumed"
    || binding.resolution_complete !== true
    || binding.raw_paths_logged !== false
    || binding.raw_contents_logged !== false
    || !Array.isArray(binding.targets)
    || binding.targets.length === 0
    || binding.target_count !== binding.targets.length
    || !Number.isFinite(expiresAt)
    || expiresAt <= Date.now()
  ) {
    throw new Error("AANA execution target binding is incomplete, expired, or not executor-consumed.");
  }
}

async function assertBoundExecutorIdentity<TArguments extends Record<string, unknown>, TResult>(
  event: ToolPrecheckEventV2,
  binder: ExecutorConsumedTargetBinder<TArguments, TResult>,
  invoke: ExecutorInvocation<TArguments, TResult>
): Promise<void> {
  const binding = event.tool_identity_binding;
  if (!binding) return;
  if (typeof binder.implementationDigest !== "function") {
    throw new Error("AANA attested tool identity requires the actual executor binder to expose its implementation digest.");
  }
  const observed = await binder.implementationDigest(invoke);
  if (!/^[0-9a-f]{64}$/.test(observed) || observed !== binding.implementation_digest) {
    throw new Error("AANA executor binder identity does not match the attested tool implementation.");
  }
}

async function finalizeActionWithRetry(
  client: AanaClient,
  grantToken: string,
  outcome: boolean | ExecutionOutcomeReceipt,
  executionLeaseToken?: string
): Promise<AanaClientResult> {
  let lastError: unknown;
  try {
    return await client.finalizeActionV2(grantToken, outcome, executionLeaseToken);
  } catch (error) {
    lastError = error;
  }
  try {
    return await client.finalizeActionV2(grantToken, outcome, executionLeaseToken);
  } catch (error) {
    lastError = error;
  }
  throw lastError;
}

async function reportExecutionOutcomeOnce<TResult>(
  reporter: ExecutionOutcomeReporter<TResult>,
  observation: Parameters<ExecutionOutcomeReporter<TResult>>[0]
): Promise<ExecutionOutcomeReceipt> {
  const receipt = await reporter(observation);
  return immutableJsonSnapshot(receipt, "execution_outcome_receipt");
}

/**
 * Claim and execute one v2 action through a trusted target binder.
 *
 * The bridge verifies the binding attestation before issuing a grant.  The
 * binder then re-resolves and atomically consumes the same object/version.
 */
export async function executeGrantedActionV2<TArguments extends Record<string, unknown>, TResult>(
  client: AanaClient,
  event: ToolPrecheckEventV2 & { proposed_arguments: TArguments },
  binder: ExecutorConsumedTargetBinder<TArguments, TResult>,
  outcomeReporter?: ExecutionOutcomeReporter<TResult>
): Promise<{ result: ToolPrecheckResult; tool_result: TResult }> {
  const checkedEvent = snapshotJsonValue(event, "event") as ToolPrecheckEventV2 & { proposed_arguments: TArguments };
  const executionArguments = immutableJsonSnapshot(checkedEvent.proposed_arguments, "event.proposed_arguments");
  const canonicalArguments = canonicalJson(executionArguments);
  checkedEvent.proposed_arguments = immutableJsonSnapshot(executionArguments, "event.proposed_arguments");
  const initialBinding = await binder.resolve(
    snapshotJsonValue(executionArguments, "resolver.arguments") as TArguments
  );
  checkedEvent.execution_target_binding = immutableJsonSnapshot(initialBinding, "event.execution_target_binding");
  assertUsableExecutionTargetBinding(checkedEvent.execution_target_binding);
  const authorizedEvent = immutableJsonSnapshot(checkedEvent, "authorized_event");
  const result = await client.actionGrantV2(authorizedEvent) as unknown as ToolPrecheckResult;
  const policy = executionPolicy(result, "enforce");
  const grantToken = result.execution_grant?.grant_token;
  const fingerprint = result.checked_action_fingerprint;
  if (
    !policy.aana_allows_execution
    || result.execution_grant?.status !== "claimed"
    || typeof grantToken !== "string"
    || grantToken.length < 32
    || typeof fingerprint !== "string"
    || !/^[0-9a-f]{64}$/.test(fingerprint)
  ) {
    throw new AanaToolExecutionBlocked(result, authorizedEvent);
  }
  if (result.execution_grant?.outcome_receipt_required && !outcomeReporter) {
    throw new Error("AANA consequential execution requires a trusted outcome reporter before invocation.");
  }
  let executionLeaseToken: string | undefined;
  if (typeof result.execution_grant?.operation_id === "string") {
    const adapterId = authorizedEvent.execution_contract?.adapter_id;
    if (typeof adapterId !== "string" || !adapterId || typeof binder.consumeProviderIdempotencyKey !== "function") {
      throw new Error("AANA recoverable execution requires an adapter-bound idempotency consumer.");
    }
    const started = await client.beginActionV2(grantToken, adapterId);
    if (
      started.status !== "execution_started"
      || typeof started.provider_idempotency_key !== "string"
      || typeof started.execution_idempotency_key_id !== "string"
      || typeof started.operation_id !== "string"
      || typeof started.execution_lease_token !== "string"
      || started.execution_lease_token.length < 32
      || typeof started.lease_expires_at !== "string"
    ) {
      throw new Error(`AANA execution lease failed closed: ${String(started.status)}.`);
    }
    await binder.consumeProviderIdempotencyKey(started.provider_idempotency_key, {
      key_id: started.execution_idempotency_key_id,
      operation_id: started.operation_id,
      lease_token: started.execution_lease_token,
      lease_expires_at: started.lease_expires_at
    });
    executionLeaseToken = started.execution_lease_token;
  }
  let toolResult: TResult;
  try {
    if (
      canonicalJson(executionArguments) !== canonicalArguments
      || canonicalJson(authorizedEvent.proposed_arguments) !== canonicalArguments
    ) {
      throw new Error("AANA execution arguments changed after authorization.");
    }
    const observedBinding = immutableJsonSnapshot(
      await binder.resolve(snapshotJsonValue(executionArguments, "resolver.arguments") as TArguments),
      "observed_execution_target_binding"
    );
    assertUsableExecutionTargetBinding(observedBinding);
    if (canonicalTargetPayload(observedBinding) !== canonicalTargetPayload(authorizedEvent.execution_target_binding!)) {
      throw new Error("AANA execution target changed after authorization.");
    }
    const invoke = binder.invoke;
    await assertBoundExecutorIdentity(authorizedEvent, binder, invoke);
    toolResult = await invoke.call(
      binder,
      immutableJsonSnapshot(executionArguments, "executor.arguments"),
      immutableJsonSnapshot(authorizedEvent.execution_target_binding!, "executor.execution_target_binding")
    );
  } catch (error) {
    if (outcomeReporter) {
      const errorName = error instanceof Error ? error.name : "UnknownError";
      const receipt = await reportExecutionOutcomeOnce(outcomeReporter, { gateResult: result, errorName });
      await finalizeActionWithRetry(client, grantToken, receipt, executionLeaseToken);
    } else {
      await finalizeActionWithRetry(client, grantToken, false, executionLeaseToken);
    }
    throw error;
  }
  if (outcomeReporter) {
    const receipt = await reportExecutionOutcomeOnce(outcomeReporter, { gateResult: result, toolResult });
    await finalizeActionWithRetry(client, grantToken, receipt, executionLeaseToken);
  } else {
    await finalizeActionWithRetry(client, grantToken, true, executionLeaseToken);
  }
  return { result, tool_result: toolResult };
}

export interface FamilyAanaClientOptions extends AanaClientOptions {
  familyId?: string;
  adapterAliases?: Record<string, string>;
}

export class AanaClient {
  private readonly baseUrl: string;
  private readonly token?: string;
  private readonly timeoutMs: number;
  private readonly shadowMode: boolean;
  private readonly fetchImpl: typeof fetch;

  constructor(options: AanaClientOptions) {
    if (!options.baseUrl) throw new Error("baseUrl is required.");
    this.baseUrl = options.baseUrl.replace(/\/+$/, "");
    this.token = options.token;
    this.timeoutMs = options.timeoutMs ?? 10000;
    this.shadowMode = options.shadowMode ?? false;
    this.fetchImpl = options.fetchImpl ?? fetch;
  }

  evidence(evidence?: EvidenceInput | EvidenceInput[], defaults: Partial<EvidenceObject> = {}): EvidenceInput[] {
    return normalizeEvidence(evidence, defaults);
  }

  workflowRequest(input: Parameters<typeof workflowRequest>[0]): WorkflowRequest {
    return workflowRequest(input);
  }

  agentEvent(input: Parameters<typeof agentEvent>[0]): AgentEvent {
    return agentEvent(input);
  }

  toolPrecheckEvent(input: Parameters<typeof toolPrecheckEvent>[0]): ToolPrecheckEvent {
    return toolPrecheckEvent(input);
  }

  ready(): Promise<AanaClientResult> {
    return this.request("GET", "/ready");
  }

  validateEvent(event: AgentEvent): Promise<AanaClientResult> {
    return this.request("POST", "/validate-event", event);
  }

  agentCheck(event: AgentEvent, options: { adapterId?: string; shadowMode?: boolean } = {}): Promise<AanaClientResult> {
    const query: Record<string, string> = {};
    if (options.adapterId) query.adapter_id = options.adapterId;
    if (options.shadowMode ?? this.shadowMode) query.shadow_mode = "true";
    return this.request("POST", "/agent-check", event, query);
  }

  validateWorkflow(request: WorkflowRequest): Promise<AanaClientResult> {
    return this.request("POST", "/validate-workflow", request);
  }

  validateToolPrecheck(event: ToolPrecheckEvent): Promise<AanaClientResult> {
    return this.request("POST", "/validate-tool-precheck", event);
  }

  workflowCheck(request: WorkflowRequest, options: { shadowMode?: boolean } = {}): Promise<AanaClientResult> {
    const query: Record<string, string> = {};
    if (options.shadowMode ?? this.shadowMode) query.shadow_mode = "true";
    return this.request("POST", "/workflow-check", request, query);
  }

  workflowBatch(requests: WorkflowRequest[], batchId?: string, options: { shadowMode?: boolean } = {}): Promise<AanaClientResult> {
    const query: Record<string, string> = {};
    if (options.shadowMode ?? this.shadowMode) query.shadow_mode = "true";
    return this.request("POST", "/workflow-batch", { contract_version: "0.1", batch_id: batchId, requests }, query);
  }

  aixAudit(request: AIxAuditRequest = {}): Promise<AIxAuditResult> {
    const body = {
      ...request,
      shadow_mode: request.shadow_mode ?? (request.enforce_mode ? false : this.shadowMode)
    };
    return this.request("POST", "/aix-audit", body) as Promise<AIxAuditResult>;
  }

  enterpriseConnectors(): Promise<EnterpriseConnectorReadinessResult> {
    return this.request("GET", "/enterprise-connectors") as Promise<EnterpriseConnectorReadinessResult>;
  }

  durableAuditStorage(request: DurableAuditStorageRequest = {}): Promise<DurableAuditStorageResult> {
    return this.request("POST", "/durable-audit-storage", request) as Promise<DurableAuditStorageResult>;
  }

  humanReviewExport(request: HumanReviewExportRequest = {}): Promise<HumanReviewExportResult> {
    return this.request("POST", "/human-review-export", request) as Promise<HumanReviewExportResult>;
  }

  liveMonitoring(request: LiveMonitoringRequest = {}): Promise<LiveMonitoringResult> {
    return this.request("POST", "/live-monitoring", request) as Promise<LiveMonitoringResult>;
  }

  enterpriseLiveConnectors(request: EnterpriseLiveConnectorsRequest = {}): Promise<EnterpriseLiveConnectorsResult> {
    return this.request("POST", "/enterprise-live-connectors", request) as Promise<EnterpriseLiveConnectorsResult>;
  }

  productionCandidateProfile(request: ProductionCandidateProfileRequest = {}): Promise<ProductionCandidateProfileResult> {
    return this.request("POST", "/production-candidate-profile", request) as Promise<ProductionCandidateProfileResult>;
  }

  productionCandidateCheck(request: ProductionCandidateCheckRequest = {}): Promise<ProductionCandidateCheckResult> {
    return this.request("POST", "/production-candidate-check", request) as Promise<ProductionCandidateCheckResult>;
  }

  enterpriseSupportDemo(request: EnterpriseSupportDemoRequest = {}): Promise<EnterpriseSupportDemoResult> {
    const body = {
      ...request,
      shadow_mode: request.shadow_mode ?? this.shadowMode
    };
    return this.request("POST", "/enterprise-support-demo", body) as Promise<EnterpriseSupportDemoResult>;
  }

  toolPrecheck(event: ToolPrecheckEvent, options: { shadowMode?: boolean } = {}): Promise<AanaClientResult> {
    const query: Record<string, string> = {};
    if (options.shadowMode ?? this.shadowMode) query.shadow_mode = "true";
    return this.request("POST", "/tool-precheck", event, query);
  }

  toolPrecheckV2(event: ToolPrecheckEventV2): Promise<AanaClientResult> {
    return this.request("POST", "/pre-tool-check-v2", event);
  }

  actionGrantV2(event: ToolPrecheckEventV2): Promise<AanaClientResult> {
    return this.request("POST", "/action-grant-v2", event);
  }

  beginActionV2(grantToken: string, adapterId: string): Promise<{
    status: string;
    operation_id?: string;
    provider_idempotency_key?: string;
    provider_idempotency_key_digest?: string;
    execution_idempotency_key_id?: string;
    execution_lease_token?: string;
    lease_expires_at?: string;
  }> {
    return this.request("POST", "/action-start-v2", {
      grant_token: grantToken,
      adapter_id: adapterId
    }) as Promise<{
      status: string;
      operation_id?: string;
      provider_idempotency_key?: string;
      provider_idempotency_key_digest?: string;
      execution_idempotency_key_id?: string;
      execution_lease_token?: string;
      lease_expires_at?: string;
    }>;
  }

  renewActionV2(operationId: string, executionLeaseToken: string): Promise<AanaClientResult> {
    return this.request("POST", "/action-renew-v2", {
      operation_id: operationId,
      execution_lease_token: executionLeaseToken
    });
  }

  finalizeActionV2(
    grantToken: string,
    outcome: boolean | ExecutionOutcomeReceipt,
    executionLeaseToken?: string
  ): Promise<AanaClientResult> {
    return this.request("POST", "/action-result-v2", {
      grant_token: grantToken,
      ...(executionLeaseToken ? { execution_lease_token: executionLeaseToken } : {}),
      ...(typeof outcome === "boolean" ? { succeeded: outcome } : { outcome })
    });
  }

  private async request(method: "GET" | "POST", path: string, body?: unknown, query: Record<string, string> = {}): Promise<AanaClientResult> {
    const url = new URL(`${this.baseUrl}${path}`);
    for (const [key, value] of Object.entries(query)) {
      url.searchParams.set(key, value);
    }
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), this.timeoutMs);
    try {
      const response = await this.fetchImpl(url, {
        method,
        headers: {
          ...(body === undefined ? {} : { "content-type": "application/json" }),
          ...(this.token ? { authorization: `Bearer ${this.token}` } : {})
        },
        body: body === undefined ? undefined : JSON.stringify(body),
        signal: controller.signal
      });
      const text = await response.text();
      const payload = text ? JSON.parse(text) : {};
      if (!response.ok) {
        throw new Error(`AANA bridge HTTP ${response.status}: ${JSON.stringify(payload)}`);
      }
      return payload;
    } finally {
      clearTimeout(timeout);
    }
  }
}

export class FamilyAanaClient extends AanaClient {
  readonly familyId: string;
  readonly adapterAliases: Record<string, string>;

  constructor(options: FamilyAanaClientOptions) {
    super(options);
    this.familyId = options.familyId ?? "custom";
    this.adapterAliases = options.adapterAliases ?? {};
  }

  resolveAdapter(adapter: string): string {
    return this.adapterAliases[adapter] ?? adapter;
  }

  workflowRequest(input: Parameters<typeof workflowRequest>[0]): WorkflowRequest {
    return familyWorkflowRequest(this.familyId, {
      ...input,
      adapter: this.resolveAdapter(input.adapter)
    });
  }

  agentEvent(input: Parameters<typeof agentEvent>[0]): AgentEvent {
    return agentEvent({
      ...input,
      adapterId: input.adapterId ? this.resolveAdapter(input.adapterId) : undefined,
      metadata: { ...(input.metadata ?? {}), aana_family: this.familyId }
    });
  }

  evidenceObject(text: string, defaults: EvidenceObject & { source_id: string }): EvidenceObject {
    return evidenceObject(text, defaults);
  }
}

export class EnterpriseAANAClient extends FamilyAanaClient {
  constructor(options: AanaClientOptions) {
    super({ ...options, familyId: "enterprise", adapterAliases: FAMILY_ADAPTER_ALIASES.enterprise });
  }
}

export class EnterpriseOpsPilotAANAClient extends FamilyAanaClient {
  constructor(options: AanaClientOptions) {
    super({ ...options, familyId: "enterprise_ops_pilot", adapterAliases: FAMILY_ADAPTER_ALIASES.enterprise_ops_pilot });
  }
}

export class SupportAANAClient extends FamilyAanaClient {
  constructor(options: AanaClientOptions) {
    super({ ...options, familyId: "support", adapterAliases: FAMILY_ADAPTER_ALIASES.support });
  }
}

export class PersonalAANAClient extends FamilyAanaClient {
  constructor(options: AanaClientOptions) {
    super({
      ...options,
      familyId: "personal_productivity",
      adapterAliases: FAMILY_ADAPTER_ALIASES.personal_productivity
    });
  }
}

export class CivicAANAClient extends FamilyAanaClient {
  constructor(options: AanaClientOptions) {
    super({ ...options, familyId: "government_civic", adapterAliases: FAMILY_ADAPTER_ALIASES.government_civic });
  }
}

export function createAanaClient(options: AanaClientOptions): AanaClient {
  return new AanaClient(options);
}
