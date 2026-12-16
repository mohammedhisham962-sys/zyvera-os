export type Role =
  | 'SUPER_ADMIN'
  | 'ADMIN'
  | 'PROJECT_MANAGER'
  | 'DEVELOPER'
  | 'QA_ENGINEER'
  | 'SECURITY_ENGINEER'
  | 'CLIENT_ADMIN'
  | 'CLIENT_MEMBER';

export interface UserDto {
  id: string;
  email: string;
  full_name: string;
  platform_role?: Role | string | null;
  is_active: boolean;
  is_verified: boolean;
  created_at: string;
}

export interface OrganizationDto {
  id: string;
  name: string;
  slug: string;
  status: string;
  created_at: string;
}

export interface MembershipDto {
  id: string;
  organization_id: string;
  user_id: string;
  role: Role | string;
  created_at: string;
}

export interface RegisterPayload {
  email: string;
  full_name: string;
  password: string;
  organization_name: string;
  organization_slug?: string;
}

export interface LoginPayload {
  email: string;
  password: string;
}

/** Returned directly by FastAPI /api/v1/auth/login and /register (server-side only). */
export interface BackendTokenResponse {
  access_token: string;
  token_type: 'bearer';
  expires_in: number;
  user: UserDto;
  organization: OrganizationDto | null;
  memberships: MembershipDto[];
}

/** Returned to browser clients by Next.js /api/auth/* BFF (token intentionally omitted). */
export interface ClientAuthSessionResponse {
  user: UserDto;
  organization: OrganizationDto | null;
  memberships: MembershipDto[];
}

export interface MeResponse {
  user: UserDto;
  memberships: MembershipDto[];
}

export interface LogoutResponse {
  message: string;
}

export interface ApiErrorBody {
  detail?: string | Array<{ msg?: string; loc?: Array<string | number> }>;
}

export interface OrganizationSummaryDto {
  id: string;
  name: string;
  slug: string;
  status: 'active' | 'suspended' | 'archived' | string;
  member_count: number;
  project_count: number;
  created_at: string;
  updated_at: string;
}

export interface MembershipDetailDto {
  id: string;
  organization_id: string;
  user_id: string;
  role: Role | string;
  user_email: string;
  user_full_name: string;
  user_is_active: boolean;
  created_at: string;
}

export interface InvitationDto {
  id: string;
  organization_id: string;
  email: string;
  full_name: string | null;
  role: Role | string;
  status: 'pending' | 'accepted' | 'revoked' | 'expired' | string;
  expires_at: string;
  accepted_at: string | null;
  created_at: string;
}

export interface InvitationCreatedDto extends InvitationDto {
  dev_setup_path: string | null;
}

export type RepositoryProvider = 'github' | 'gitlab' | 'bitbucket' | 'custom';

export type ProjectMemberRole =
  | 'project_manager'
  | 'developer'
  | 'qa_engineer'
  | 'security_engineer'
  | 'client_stakeholder'
  | 'contributor';

export interface ProjectMemberDto {
  id: string;
  organization_id: string;
  project_id: string;
  user_id: string;
  project_role: ProjectMemberRole | string;
  user_email: string;
  user_full_name: string;
  created_at: string;
}

export interface ProjectDto {
  id: string;
  organization_id: string;
  organization_name: string | null;
  organization_slug: string | null;
  name: string;
  project_key: string;
  description: string | null;
  repository_provider: RepositoryProvider | string | null;
  repository_url: string | null;
  default_branch: string;
  technology_stack: string[];
  project_manager_id: string | null;
  project_manager_name: string | null;
  project_manager_email: string | null;
  member_count: number;
  status: 'active' | 'archived' | string;
  created_at: string;
  updated_at: string;
}

export interface ProjectDetailDto extends ProjectDto {
  members: ProjectMemberDto[];
}

export interface ProjectCreatePayload {
  name: string;
  project_key?: string;
  description?: string | null;
  repository_provider: RepositoryProvider;
  repository_url?: string | null;
  default_branch: string;
  technology_stack: string[];
  project_manager_id?: string | null;
}

export interface ProjectUpdatePayload {
  name?: string;
  project_key?: string;
  description?: string | null;
  repository_provider?: RepositoryProvider;
  repository_url?: string | null;
  default_branch?: string;
  technology_stack?: string[];
  project_manager_id?: string | null;
}

export type TicketType = 'FEATURE' | 'BUG' | 'MAINTENANCE';
export type TicketPriority = 'LOW' | 'MEDIUM' | 'HIGH' | 'CRITICAL';
export type TicketStatus =
  | 'SUBMITTED'
  | 'TRIAGE'
  | 'AWAITING_CLARIFICATION'
  | 'PLANNED'
  | 'APPROVED_FOR_DEVELOPMENT'
  | 'IN_PROGRESS'
  | 'CODE_REVIEW'
  | 'TESTING'
  | 'SECURITY_REVIEW'
  | 'CLIENT_REVIEW'
  | 'AWAITING_DEPLOYMENT_APPROVAL'
  | 'READY_TO_DEPLOY'
  | 'DEPLOYED'
  | 'COMPLETED'
  | 'REJECTED'
  | 'BLOCKED'
  | 'CANCELLED';

export type TicketCommentVisibility = 'public' | 'internal';

export type TicketCommentType =
  | 'COMMENT'
  | 'INTERNAL_NOTE'
  | 'CLARIFICATION_REQUEST'
  | 'CLARIFICATION_RESPONSE';

export interface TicketCommentDto {
  id: string;
  organization_id: string;
  ticket_id: string;
  author_id: string | null;
  author_name: string;
  author_email: string | null;
  body: string;
  visibility: TicketCommentVisibility | string;
  comment_type: TicketCommentType | string;
  created_at: string;
  updated_at: string;
}

export type TicketActivityKind =
  | 'status_transition'
  | 'comment'
  | 'clarification_request'
  | 'clarification_response'
  | 'internal_note'
  | 'attachment';

export interface TicketActivityDto {
  id: string;
  kind: TicketActivityKind | string;
  created_at: string;
  actor_id: string | null;
  actor_name: string | null;
  actor_email: string | null;
  from_status: string | null;
  to_status: string | null;
  reason: string | null;
  body: string | null;
  visibility: TicketCommentVisibility | string | null;
  filename: string | null;
  content_type: string | null;
  size_bytes: number | null;
}

export interface TicketAttachmentDto {
  id: string;
  organization_id: string;
  ticket_id: string;
  uploaded_by: string | null;
  uploader_name: string | null;
  filename: string;
  content_type: string;
  size_bytes: number;
  storage_key: string | null;
  created_at: string;
}

export interface TicketDto {
  id: string;
  organization_id: string;
  organization_name: string | null;
  project_id: string;
  project_name: string | null;
  project_key: string | null;
  ticket_number: string;
  title: string;
  description: string;
  ticket_type: TicketType | string;
  priority: TicketPriority | string;
  status: TicketStatus | string;
  created_by: string;
  creator_name: string | null;
  assignee_id: string | null;
  assignee_name: string | null;
  assignee_email: string | null;
  due_date: string | null;
  assigned_agent: string | null;
  version: number;
  blocked_from_status: TicketStatus | string | null;
  blocked_reason: string | null;
  comment_count: number;
  attachment_count: number;
  created_at: string;
  updated_at: string;
}

export interface TicketDetailDto extends TicketDto {
  comments: TicketCommentDto[];
  attachments: TicketAttachmentDto[];
  allowed_transitions: TicketStatus[];
}

export interface WorkflowTransitionRuleDto {
  from: TicketStatus;
  to: TicketStatus;
}

export interface ProjectWorkflowDto {
  project_id: string;
  disabled_transitions: WorkflowTransitionRuleDto[];
  required_reasons: WorkflowTransitionRuleDto[];
  blocking_enabled: boolean;
  cancellation_enabled: boolean;
  statuses: TicketStatus[];
  transitions: WorkflowTransitionRuleDto[];
}

export interface AcceptInvitePayload {
  token: string;
  full_name: string;
  password: string;
}

export interface TicketApprovalDto {
  id: string;
  organization_id: string;
  organization_name: string | null;
  ticket_id: string;
  ticket_number: string | null;
  ticket_title: string | null;
  ticket_status: string | null;
  ticket_version: number;
  orchestration_run_id: string | null;
  approval_type: string;
  status: 'pending' | 'approved' | 'rejected' | 'superseded' | string;
  deliverable_version: number;
  deliverable_ref: string | null;
  summary: string | null;
  requested_by: string | null;
  requested_by_name: string | null;
  decided_by: string | null;
  decided_by_name: string | null;
  decision_comment: string | null;
  decided_at: string | null;
  created_at: string;
  updated_at: string;
}

export interface NotificationDto {
  id: string;
  organization_id: string;
  user_id: string;
  ticket_id: string | null;
  event_type: string;
  title: string;
  message: string;
  channel: string;
  delivery_status: string;
  is_read: boolean;
  read_at: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}

export interface NotificationPreferenceDto {
  in_app_enabled: boolean;
  email_enabled: boolean;
  muted_events: string[];
}

export interface AgentDto {
  id: string;
  agent_type: string;
  identifier: string;
  name: string;
  version: string;
  role_title: string;
  description: string;
  system_prompt: string;
  responsibilities: string[];
  is_enabled: boolean;
  provider_name: string;
  model_name: string | null;
  credential_id: string | null;
  credential_name: string | null;
  credential_hint: string | null;
  credential_sharing_mode: string | null;
  custom_base_url: string | null;
  temperature: number;
  max_tokens: number;
  request_timeout_seconds: number;
  max_execution_seconds: number;
  retry_limit: number;
  fallback_enabled: boolean;
  fallback_provider_name: string | null;
  fallback_model_name: string | null;
  fallback_credential_id: string | null;
  last_connection_status: string;
  last_connection_tested_at: string | null;
  last_connection_latency_ms: number | null;
  last_connection_error: string | null;
  last_inference_at?: string | null;
  last_inference_provider?: string | null;
  last_inference_model?: string | null;
  allowed_tools: string[];
  restricted_tools: string[];
  permission_boundaries: string[];
  execution_state: string;
  updated_at: string;
}

export interface AICredentialAgentRefDto {
  agent_type: string;
  name: string;
}

export interface AICredentialDto {
  id: string;
  organization_id: string | null;
  name: string;
  provider_name: string;
  sharing_mode: 'independent' | 'shared' | string;
  has_api_key: boolean;
  key_hint: string | null;
  custom_base_url: string | null;
  is_active: boolean;
  assigned_agents: AICredentialAgentRefDto[];
  created_at: string;
  updated_at: string;
}

export interface AIConnectionTestDto {
  id: string;
  organization_id: string | null;
  agent_type: string | null;
  provider_name: string;
  model_name: string | null;
  credential_id: string | null;
  status: string;
  latency_ms: number | null;
  error_message: string | null;
  tested_at: string;
}

export interface AIUsageMetricDto {
  id: string;
  organization_id: string | null;
  orchestration_run_id: string | null;
  agent_type: string;
  provider_name: string;
  model_name: string;
  credential_id: string | null;
  success: boolean;
  fallback_used: boolean;
  primary_provider_name: string | null;
  primary_model_name: string | null;
  duration_ms: number;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  error_message: string | null;
  executed_at: string;
}

export interface AIUsageResponseDto {
  recent: AIUsageMetricDto[];
  summary: Array<{
    agent_type: string;
    provider_name: string;
    model_name: string;
    calls: number;
    total_tokens: number;
    avg_duration_ms: number;
    fallback_count: number;
  }>;
}

export interface AIGatewayOverviewDto {
  total_agents: number;
  enabled_agents: number;
  active_connections: number;
  failed_connections: number;
  agents_using_shared_credentials: number;
  agents_using_independent_credentials: number;
  total_configured_models: number;
  total_credentials: number;
  total_executions: number;
  fallback_executions: number;
  total_tokens: number;
}

export interface AIProviderModelsDto {
  provider_name: string;
  models: string[];
  source: string;
  detail: string;
}

export interface AgentInferenceTestDto {
  success: boolean;
  agent_type: string;
  provider_name: string;
  model_name: string;
  is_mock: boolean;
  fallback_used: boolean;
  primary_provider_name: string | null;
  primary_model_name: string | null;
  duration_ms: number;
  usage: Record<string, number>;
  output_preview: string | null;
  error_message: string | null;
}

export interface AIProviderDto {
  id: string;
  provider_name: string;
  display_name: string;
  is_enabled: boolean;
  is_default: boolean;
  default_model: string | null;
  available_models: string[];
  base_url: string | null;
  has_api_key: boolean;
  key_hint: string | null;
  max_requests_per_minute: number;
  usage_requests: number;
  usage_tokens: number;
  last_health_status: string;
  last_checked_at: string | null;
}

export interface OrchestrationRunDto {
  id: string;
  organization_id: string;
  project_id: string;
  ticket_id: string;
  thread_id: string;
  engine_mode: string;
  plan_hash: string;
  current_node: string;
  status: string;
  retry_count: number;
  error_message: string | null;
  metadata_json: Record<string, unknown>;
  created_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface OrchestrationRunDetailDto extends OrchestrationRunDto {
  plan_summary: string | null;
  needs_clarification: boolean;
  clarification_question: string | null;
  subtasks: Array<{
    id: string;
    sequence_order: number;
    title: string;
    agent_type: string;
    depends_on: string[];
    acceptance_criteria: string[];
    estimated_minutes: number;
    status: string;
  }>;
  assignments: Array<{
    id: string;
    subtask_id: string;
    agent_type: string;
    status: string;
    retry_count: number;
    max_retries: number;
    output: Record<string, unknown> | null;
    error_message: string | null;
    assigned_at: string;
    completed_at: string | null;
  }>;
  failures: Array<{
    id: string;
    agent_type: string;
    error_type: string;
    error_message: string | null;
    handled_by: string | null;
    triggered_retry: boolean;
    failed_at: string;
  }>;
  events: Array<{
    id: string;
    subtask_id: string | null;
    agent_type: string;
    event_type: string;
    payload: Record<string, unknown>;
    occurred_at: string;
  }>;
  checkpoints: Array<{
    checkpoint_id: string;
    parent_checkpoint_id: string | null;
    node: string | null;
    step: number | null;
    persisted_at: string | null;
  }>;
  workspace: {
    id: string;
    branch_name: string;
    status: string;
    changed_files: string[];
    diff_summary: string | null;
    commit_sha: string | null;
    pr_number: number | null;
    pr_url: string | null;
    is_mock_pr?: boolean;
    pr_state?: string | null;
    pr_merged?: boolean;
    pr_synced_at?: string | null;
    test_output: string | null;
  } | null;
}

export interface RepoConfigDto {
  project_id: string;
  organization_id: string;
  provider: string;
  repo_owner: string | null;
  repo_name: string | null;
  local_repo_path: string | null;
  default_branch: string;
  auth_mode: string;
  has_token: boolean;
  token_hint: string | null;
  last_status: string;
  last_verified_at: string | null;
}

export interface OverviewMetricsDto {
  organizations_count: number;
  projects_count: number;
  tickets_total: number;
  tickets_active: number;
  pending_approvals: number;
  active_orchestrations: number;
  failed_orchestrations: number;
  database_status: string;
  orchestrator_engine_mode: string;
  orchestrator_note: string | null;
}

export interface AuditLogDto {
  id: string;
  organization_id: string;
  actor_user_id: string | null;
  action: string;
  entity_type: string;
  entity_id: string | null;
  metadata: Record<string, unknown>;
  created_at: string;
}
