import { supabase } from "./supabase";
import { ApiError, NetworkError, logError } from "./errors";
import { getApiEndpoint, appConfig, safeLog } from "./config";
import { fetchWithFallback } from "./fetch-with-fallback";
import type { Project, ProjectCreate, ProjectUpdate } from "@/types/project";
import type {
  Goal,
  GoalCreate,
  GoalUpdate,
  GoalDependency,
  GoalDependencyCreate,
} from "@/types/goal";
import type {
  Task,
  TaskCreate,
  TaskUpdate,
  TaskDependency,
  TaskDependencyContext,
  TaskDependencyGraphResponse,
  TaskRecommendation,
  TaskWorkspaceFilters,
  TaskWorkspaceItem,
  TaskWorkspacePage,
  TaskWorkspaceSummary,
  BulkTaskMutation,
  BulkTaskPreview,
  BulkTaskApplyRequest,
} from "@/types/task";
import type { Log, LogCreate, LogUpdate } from "@/types/log";
import type {
  ProjectProgress,
  GoalProgress,
  TaskProgress,
} from "@/types/progress";
import type {
  ProjectTimelineData,
  TimelineOverviewData,
} from "@/types/timeline";
import type {
  WorkloadAnalysis,
  PrioritySuggestions,
  ScheduleRequest,
  ScheduleResult,
  SchedulerSolverConfig,
  SchedulerTuningConfig,
} from "@/types/ai-planning";
import type {
  DailySchedule,
  TestSchedulerResponse,
} from "@/types/api-responses";
import type {
  WorkSession,
  WorkSessionStartRequest,
  WorkSessionCheckoutRequest,
  WorkSessionUpdateRequest,
  WorkSessionResumeRequest,
  WorkSessionSwitchRequest,
  WorkSessionSwitchResponse,
  WorkSessionResumeContext,
  WorkRecordEntry,
} from "@/types/work-session";
import type {
  RescheduleSuggestion,
  RescheduleDecision,
  RescheduleDecisionRequest,
  WorkSessionWithReschedule,
} from "@/types/reschedule";
import type { SortOptions } from "@/types/sort";
import type {
  ContextNote,
  ContextNoteUpdate,
  NoteSection,
  NoteAttachment,
  NoteAttachmentTarget,
  NoteAttachmentUrlsResponse,
  NoteAttachmentUsage,
  TaskNoteMarkdown,
} from "@/types/context-note";
import type {
  ContextExportOptions,
  ContextExportResponse,
  ContextExportScope,
} from "@/types/context-export";
import type {
  QuickTask,
  QuickTaskCreate,
  QuickTaskUpdate,
  QuickTaskConvertRequest,
} from "@/types/quick-task";
import type {
  AgentAuditLog,
  AgentScopeCatalog,
  AgentToken,
  AgentTokenCreate,
  AgentTokenCreated,
} from "@/types/agent-token";
import type {
  Proposal,
  ProposalAcceptRequest,
  ProposalListFilters,
  ProposalListResponse,
  ProposalRejectRequest,
  ProposalSummary,
} from "@/types/proposal";
import type {
  AgentRunAcceptRequest,
  AgentRunContextPreview,
  AgentRunCreateRequest,
  AgentRunDetail,
  AgentRunListFilters,
  AgentRunListResponse,
  AgentRunResumeRequest,
  AgentRunsWaiting,
  AgentWorker,
} from "@/types/agent-run";
import type {
  TriageApplyRequest,
  TriageApplyResponse,
  TriageCapacitySettings,
  TriageCapacitySettingsUpdate,
  TriageItemOverrideRequest,
  TriageRun,
  TriageRunCreateRequest,
} from "@/types/triage";
import type {
  WeeklyRhythm,
  WeeklyRhythmBlockInput,
} from "@/types/weekly-rhythm";
import type {
  WeeklyNote,
  WeeklyNoteListQuery,
  WeeklyNoteListResponse,
  WeeklyNoteUpdate,
  WeekStartSettings,
} from "@/types/weekly-note";
import type { TaskStatus } from "@/types/task";
import type {
  GoalTaskDraftApplyRequest,
  GoalTaskDraftApplyResponse,
  GoalTaskDraftJobResponse,
  GoalTaskDraftJobStatusResponse,
  GoalTaskDraftRequest,
  GoalTaskDraftResponse,
} from "@/types/ai-drafts";
import type { RecentDashboardItem } from "@/types/dashboard";
import type {
  DailyPlanDocumentV1,
  DailyPlanHistoryQuery,
  DailyPlanHistoryResponse,
  DailyPlanResponse,
  DailyPlanTaskActionRequest,
  DailyPlanTaskActionResponse,
} from "@/types/daily-plan";

export const DEFAULT_TASK_PAGE_LIMIT = 100;
const AI_DRAFT_REQUEST_TIMEOUT_MS = 30000;

/**
 * Builds the query string for a context export request.
 */
export function buildContextExportQuery(options: ContextExportOptions): string {
  const params = new URLSearchParams({
    include_completed: String(options.includeCompleted),
    include_work_sessions: String(options.includeWorkSessions),
    include_daily_plans: String(options.includeDailyPlans),
    include_note_logs: String(options.includeNoteLogs),
  });
  if (options.periodDays !== null) {
    params.set("period_days", String(options.periodDays));
  }
  return params.toString();
}

/**
 * Where the web reads and saves one of an item's two notes. The overview is
 * the default, so its URL carries no query.
 */
function noteUrl(
  collection: "projects" | "goals" | "tasks",
  id: string,
  section: NoteSection = "overview",
): string {
  const url = `/api/notes/${collection}/${id}`;
  return section === "overview" ? url : `${url}?section=${section}`;
}

type RawTask = Omit<Task, "estimate_hours"> & {
  estimate_hours: number | string | null | undefined;
};

const normalizeEstimateHours = (
  estimateHours: RawTask["estimate_hours"],
): number => {
  if (typeof estimateHours === "number") {
    return Number.isFinite(estimateHours) ? estimateHours : 0;
  }

  if (typeof estimateHours === "string") {
    const parsed = Number.parseFloat(estimateHours);
    return Number.isFinite(parsed) ? parsed : 0;
  }

  return 0;
};

const normalizeTask = (task: RawTask): Task => ({
  ...task,
  estimate_hours: normalizeEstimateHours(task.estimate_hours),
});

const normalizeTasks = (tasks: RawTask[]): Task[] => tasks.map(normalizeTask);

type RawWorkspaceItem = Omit<
  TaskWorkspaceItem,
  "estimate_hours" | "remaining_estimate_hours"
> & {
  estimate_hours: number | string | null | undefined;
  remaining_estimate_hours: number | string | null | undefined;
};

const normalizeWorkspaceItem = (task: RawWorkspaceItem): TaskWorkspaceItem => ({
  ...task,
  estimate_hours: normalizeEstimateHours(task.estimate_hours),
  remaining_estimate_hours: normalizeEstimateHours(
    task.remaining_estimate_hours,
  ),
});

// Helper function to ensure HTTPS protocol
const ensureHttps = (url: string): string => {
  if (!url) return url;

  // Force HTTPS for production API endpoints
  if (appConfig.security.enforceHttps && url.startsWith("http://")) {
    const httpsUrl = url.replace("http://", "https://");
    safeLog("info", `🔒 ensureHttps: Converting ${url} to ${httpsUrl}`);
    return httpsUrl;
  }

  return url;
};

type ApiRequestOptions = RequestInit & {
  enableFallback?: boolean;
  maxRetries?: number;
  retryDelay?: number;
  timeout?: number;
};

const extractApiErrorMessage = (
  errorData: Record<string, unknown>,
  fallback: string,
): string => {
  const detail = errorData.detail;
  if (typeof detail === "string") return detail;
  if (detail && typeof detail === "object") {
    const nestedDetail = detail as Record<string, unknown>;
    if (typeof nestedDetail.message === "string") return nestedDetail.message;
    if (typeof nestedDetail.detail === "string") return nestedDetail.detail;
    if (typeof nestedDetail.error === "string") return nestedDetail.error;
  }
  if (typeof errorData.message === "string") return errorData.message;
  if (typeof errorData.error === "string") return errorData.error;
  return fallback;
};

// Note: getApiBaseUrl removed - use getApiEndpoint() directly

/**
 * API Client for HumanCompiler backend communication.
 * Handles authentication headers, error handling, and HTTPS enforcement.
 * Uses fetchWithFallback for retry logic and timeout handling.
 */
class ApiClient {
  private getBaseURL(): string {
    const url = getApiEndpoint();
    safeLog("debug", `🔗 ApiClient.getBaseURL() returning: ${url}`);
    return url;
  }

  private async getAuthHeaders(): Promise<Record<string, string>> {
    safeLog("debug", "🔍 [ApiClient] Getting Supabase session...");

    // Try to refresh the session first
    const {
      data: { session },
      error,
    } = await supabase.auth.getSession();

    if (error) {
      safeLog("error", "❌ [ApiClient] Supabase auth error:", error);
      throw new Error("Authentication error");
    }

    if (!session?.access_token) {
      safeLog("error", "❌ [ApiClient] No access token found");
      throw new Error("User not authenticated");
    }

    // Check if token is expired and refresh if needed
    if (session.expires_at && Date.now() / 1000 > session.expires_at - 60) {
      safeLog("debug", "🔄 [ApiClient] Token expiring soon, refreshing...");
      const { data: refreshedSession, error: refreshError } =
        await supabase.auth.refreshSession();

      if (refreshError || !refreshedSession.session) {
        safeLog(
          "error",
          "❌ [ApiClient] Failed to refresh token:",
          refreshError,
        );
        throw new Error("Failed to refresh authentication");
      }

      safeLog("info", "✅ [ApiClient] Token refreshed successfully");
      return {
        "Content-Type": "application/json",
        Authorization: `Bearer ${refreshedSession.session.access_token}`,
      };
    }

    safeLog("debug", "✅ [ApiClient] Auth headers prepared");
    return {
      "Content-Type": "application/json",
      Authorization: `Bearer ${session.access_token}`,
    };
  }

  private async request<T>(
    endpoint: string,
    options: ApiRequestOptions = {},
  ): Promise<T> {
    const { enableFallback, maxRetries, retryDelay, timeout, ...fetchOptions } =
      options;
    const context = {
      endpoint,
      method: fetchOptions.method || "GET",
      timestamp: new Date(),
    };

    safeLog("debug", "🔍 [ApiClient] Starting request:", context);

    try {
      safeLog("debug", "🔍 [ApiClient] Getting auth headers...");
      const headers = await this.getAuthHeaders();
      safeLog("debug", "✅ [ApiClient] Auth headers obtained");
      if (fetchOptions.body instanceof FormData) {
        // The browser sets the multipart boundary itself.
        delete headers["Content-Type"];
      }

      // Use enhanced fetch with fallback
      const response = await fetchWithFallback(endpoint, {
        ...fetchOptions,
        headers: {
          ...headers,
          ...fetchOptions.headers,
        },
        enableFallback: enableFallback ?? true,
        timeout: timeout ?? appConfig.api.timeout,
        maxRetries: maxRetries ?? appConfig.api.retryAttempts,
        retryDelay: retryDelay ?? appConfig.api.retryDelay,
      });

      safeLog("debug", "🔍 [ApiClient] Response received:", {
        status: response.status,
        statusText: response.statusText,
        ok: response.ok,
      });

      if (!response.ok) {
        let errorData: Record<string, unknown>;
        let errorMessage: string;

        try {
          errorData = await response.json();
          errorMessage = extractApiErrorMessage(
            errorData,
            `HTTP ${response.status}: ${response.statusText}`,
          );
        } catch {
          errorMessage = `HTTP ${response.status}: ${response.statusText}`;
          errorData = { detail: errorMessage };
        }

        const apiError = new ApiError(
          response.status,
          errorMessage,
          { ...context, statusCode: response.status, responseData: errorData },
          errorMessage,
        );

        logError(apiError, context);
        throw apiError;
      }

      // Handle 204 No Content responses
      if (response.status === 204) {
        safeLog("debug", "✅ [ApiClient] 204 No Content response");
        return {} as T;
      }

      safeLog("debug", "🔍 [ApiClient] Parsing JSON response...");
      const responseData = await response.json();
      safeLog("debug", "✅ [ApiClient] JSON response parsed successfully");
      return responseData;
    } catch (error) {
      // If it's already an ApiError or NetworkError, re-throw it
      if (error instanceof ApiError || error instanceof NetworkError) {
        throw error;
      }

      // Fallback for unknown errors
      const errorMessage =
        error instanceof Error ? error.message : String(error);
      const unknownError = new ApiError(
        500,
        `Unexpected error: ${errorMessage}`,
        context,
        "予期しないエラーが発生しました。",
      );
      logError(unknownError, context);
      throw unknownError;
    }
  }

  // === Project API methods ===

  /**
   * Fetches all projects for the authenticated user.
   *
   * @param skip - Pagination offset (default: 0)
   * @param limit - Maximum results (default: 20)
   * @param sortOptions - Sorting configuration
   * @returns Array of Project objects
   */
  async getProjects(
    skip: number = 0,
    limit: number = 20,
    sortOptions?: SortOptions,
  ): Promise<Project[]> {
    const params = new URLSearchParams({
      skip: skip.toString(),
      limit: limit.toString(),
    });

    if (sortOptions?.sortBy) {
      params.set("sort_by", sortOptions.sortBy);
    }
    if (sortOptions?.sortOrder) {
      params.set("sort_order", sortOptions.sortOrder);
    }

    return this.request<Project[]>(`/api/projects/?${params.toString()}`);
  }

  async getProject(projectId: string): Promise<Project> {
    return this.request<Project>(`/api/projects/${projectId}/`);
  }

  async createProject(projectData: ProjectCreate): Promise<Project> {
    return this.request<Project>("/api/projects/", {
      method: "POST",
      body: JSON.stringify(projectData),
    });
  }

  async updateProject(
    projectId: string,
    projectData: ProjectUpdate,
  ): Promise<Project> {
    return this.request<Project>(`/api/projects/${projectId}/`, {
      method: "PUT",
      body: JSON.stringify(projectData),
    });
  }

  async deleteProject(projectId: string): Promise<void> {
    return this.request<void>(`/api/projects/${projectId}/`, {
      method: "DELETE",
    });
  }

  // === Goal API methods ===

  /**
   * Fetches goals for a specific project.
   *
   * @param projectId - The project UUID
   * @param skip - Pagination offset (default: 0)
   * @param limit - Maximum results (default: 20)
   * @param sortOptions - Sorting configuration
   * @returns Array of Goal objects
   */
  async getGoalsByProject(
    projectId: string,
    skip: number = 0,
    limit: number = 20,
    sortOptions?: SortOptions,
  ): Promise<Goal[]> {
    const params = new URLSearchParams({
      skip: skip.toString(),
      limit: limit.toString(),
    });

    if (sortOptions?.sortBy) {
      params.set("sort_by", sortOptions.sortBy);
    }
    if (sortOptions?.sortOrder) {
      params.set("sort_order", sortOptions.sortOrder);
    }

    return this.request<Goal[]>(
      `/api/goals/project/${projectId}?${params.toString()}`,
    );
  }

  async getGoal(goalId: string): Promise<Goal> {
    return this.request<Goal>(`/api/goals/${goalId}/`);
  }

  async createGoal(goalData: GoalCreate): Promise<Goal> {
    return this.request<Goal>("/api/goals/", {
      method: "POST",
      body: JSON.stringify(goalData),
    });
  }

  async updateGoal(goalId: string, goalData: GoalUpdate): Promise<Goal> {
    return this.request<Goal>(`/api/goals/${goalId}/`, {
      method: "PUT",
      body: JSON.stringify(goalData),
    });
  }

  async deleteGoal(goalId: string): Promise<void> {
    return this.request<void>(`/api/goals/${goalId}/`, {
      method: "DELETE",
    });
  }

  // === Goal dependency methods ===

  /**
   * Creates a dependency relationship between goals.
   *
   * @param dependencyData - Dependency creation data
   * @returns Created GoalDependency object
   */
  async addGoalDependency(
    dependencyData: GoalDependencyCreate,
  ): Promise<GoalDependency> {
    return this.request<GoalDependency>("/api/goal-dependencies/", {
      method: "POST",
      body: JSON.stringify(dependencyData),
    });
  }

  async getGoalDependencies(goalId: string): Promise<GoalDependency[]> {
    return this.request<GoalDependency[]>(
      `/api/goal-dependencies/goal/${goalId}/`,
    );
  }

  async deleteGoalDependency(dependencyId: string): Promise<void> {
    return this.request<void>(`/api/goal-dependencies/${dependencyId}/`, {
      method: "DELETE",
    });
  }

  // === Task API methods ===

  /**
   * Fetches tasks for a specific goal.
   *
   * @param goalId - The goal UUID
   * @param skip - Pagination offset (default: 0)
   * @param limit - Maximum results (default: 100)
   * @param sortOptions - Sorting configuration
   * @returns Array of Task objects
   */
  async getTasksByGoal(
    goalId: string,
    skip: number = 0,
    limit: number = DEFAULT_TASK_PAGE_LIMIT,
    sortOptions?: SortOptions,
  ): Promise<Task[]> {
    const params = new URLSearchParams({
      skip: skip.toString(),
      limit: limit.toString(),
    });

    if (sortOptions?.sortBy) {
      params.set("sort_by", sortOptions.sortBy);
    }
    if (sortOptions?.sortOrder) {
      params.set("sort_order", sortOptions.sortOrder);
    }

    const tasks = await this.request<RawTask[]>(
      `/api/tasks/goal/${goalId}?${params.toString()}`,
    );
    return normalizeTasks(tasks);
  }

  async getTasksByProject(
    projectId: string,
    skip: number = 0,
    limit: number = DEFAULT_TASK_PAGE_LIMIT,
    sortOptions?: SortOptions,
  ): Promise<Task[]> {
    const params = new URLSearchParams({
      skip: skip.toString(),
      limit: limit.toString(),
    });

    if (sortOptions?.sortBy) {
      params.set("sort_by", sortOptions.sortBy);
    }
    if (sortOptions?.sortOrder) {
      params.set("sort_order", sortOptions.sortOrder);
    }

    const tasks = await this.request<RawTask[]>(
      `/api/tasks/project/${projectId}?${params.toString()}`,
    );
    return normalizeTasks(tasks);
  }

  async getTaskWorkspace(
    filters: TaskWorkspaceFilters = {},
  ): Promise<TaskWorkspacePage> {
    const params = new URLSearchParams();
    if (filters.skip !== undefined) params.set("skip", String(filters.skip));
    if (filters.limit !== undefined) params.set("limit", String(filters.limit));
    filters.status?.forEach((status) => params.append("status", status));
    if (filters.projectId) params.set("project_id", filters.projectId);
    if (filters.projectStatus)
      params.set("project_status", filters.projectStatus);
    if (filters.goalId) params.set("goal_id", filters.goalId);
    if (filters.dueBefore) params.set("due_before", filters.dueBefore);
    if (filters.dueAfter) params.set("due_after", filters.dueAfter);
    if (filters.search) params.set("search", filters.search);
    if (filters.blocked !== undefined)
      params.set("blocked", String(filters.blocked));
    if (filters.plan) params.set("plan", filters.plan);
    if (filters.sortBy) params.set("sort_by", filters.sortBy);
    if (filters.sortOrder) params.set("sort_order", filters.sortOrder);

    const page = await this.request<{
      items: RawWorkspaceItem[];
      total: number;
      skip: number;
      limit: number;
    }>(`/api/tasks?${params.toString()}`);
    return { ...page, items: page.items.map(normalizeWorkspaceItem) };
  }

  async getRecentDashboardItems(
    limit: number = 5,
  ): Promise<RecentDashboardItem[]> {
    const params = new URLSearchParams({ limit: String(limit) });
    return this.request<RecentDashboardItem[]>(
      `/api/dashboard/recent-items?${params.toString()}`,
    );
  }

  async getTaskRecommendations(): Promise<TaskRecommendation[]> {
    const recommendations = await this.request<
      Array<Omit<TaskRecommendation, "task"> & { task: RawWorkspaceItem }>
    >("/api/tasks/recommendations");
    return recommendations.map((recommendation) => ({
      ...recommendation,
      task: normalizeWorkspaceItem(recommendation.task),
    }));
  }

  async previewBulkTaskChanges(
    mutations: BulkTaskMutation[],
  ): Promise<BulkTaskPreview> {
    return this.request<BulkTaskPreview>("/api/tasks/bulk/preview", {
      method: "POST",
      body: JSON.stringify({ mutations }),
    });
  }

  async applyBulkTaskChanges(
    request: BulkTaskApplyRequest,
  ): Promise<BulkTaskPreview> {
    return this.request<BulkTaskPreview>("/api/tasks/bulk/apply", {
      method: "POST",
      body: JSON.stringify(request),
    });
  }

  async previewNaturalLanguageTaskChanges(
    instruction: string,
    taskIds: string[],
  ): Promise<BulkTaskPreview> {
    return this.request<BulkTaskPreview>(
      "/api/tasks/bulk/natural-language/preview",
      {
        method: "POST",
        body: JSON.stringify({ instruction, task_ids: taskIds }),
      },
    );
  }

  async getTaskWorkspaceSummary(
    filters: Pick<TaskWorkspaceFilters, "projectId" | "goalId" | "search"> = {},
  ): Promise<TaskWorkspaceSummary> {
    const params = new URLSearchParams();
    if (filters.projectId) params.set("project_id", filters.projectId);
    if (filters.goalId) params.set("goal_id", filters.goalId);
    if (filters.search) params.set("search", filters.search);
    return this.request<TaskWorkspaceSummary>(
      `/api/tasks/summary?${params.toString()}`,
    );
  }

  async getTaskDependencyGraph(
    filters: TaskWorkspaceFilters = {},
  ): Promise<TaskDependencyGraphResponse> {
    const params = new URLSearchParams();
    filters.status?.forEach((status) => params.append("status", status));
    if (filters.projectId) params.set("project_id", filters.projectId);
    if (filters.goalId) params.set("goal_id", filters.goalId);
    if (filters.dueBefore) params.set("due_before", filters.dueBefore);
    if (filters.dueAfter) params.set("due_after", filters.dueAfter);
    if (filters.search) params.set("search", filters.search);
    if (filters.blocked !== undefined)
      params.set("blocked", String(filters.blocked));
    if (filters.plan) params.set("plan", filters.plan);
    return this.request<TaskDependencyGraphResponse>(
      `/api/tasks/dependency-graph?${params.toString()}`,
    );
  }

  async getTaskDependencyContext(
    taskId: string,
  ): Promise<TaskDependencyContext> {
    return this.request<TaskDependencyContext>(
      `/api/tasks/${taskId}/dependency-context`,
    );
  }

  async getTask(taskId: string): Promise<Task> {
    const task = await this.request<RawTask>(`/api/tasks/${taskId}/`);
    return normalizeTask(task);
  }

  async createTask(taskData: TaskCreate): Promise<Task> {
    const task = await this.request<RawTask>("/api/tasks/", {
      method: "POST",
      body: JSON.stringify(taskData),
    });
    return normalizeTask(task);
  }

  async updateTask(taskId: string, taskData: TaskUpdate): Promise<Task> {
    const task = await this.request<RawTask>(`/api/tasks/${taskId}/`, {
      method: "PUT",
      body: JSON.stringify(taskData),
    });
    return normalizeTask(task);
  }

  async deleteTask(taskId: string): Promise<void> {
    return this.request<void>(`/api/tasks/${taskId}/`, {
      method: "DELETE",
    });
  }

  // === Task dependency methods ===

  /**
   * Creates a dependency relationship between tasks.
   *
   * @param taskId - The dependent task UUID
   * @param dependsOnTaskId - The prerequisite task UUID
   * @returns Created TaskDependency object
   */
  async addTaskDependency(
    taskId: string,
    dependsOnTaskId: string,
  ): Promise<TaskDependency> {
    return this.request<TaskDependency>(`/api/tasks/${taskId}/dependencies/`, {
      method: "POST",
      body: JSON.stringify({
        depends_on_task_id: dependsOnTaskId,
      }),
    });
  }

  async getTaskDependencies(taskId: string): Promise<TaskDependency[]> {
    return this.request<TaskDependency[]>(`/api/tasks/${taskId}/dependencies/`);
  }

  async deleteTaskDependency(
    taskId: string,
    dependencyId: string,
  ): Promise<void> {
    return this.request<void>(
      `/api/tasks/${taskId}/dependencies/${dependencyId}/`,
      {
        method: "DELETE",
      },
    );
  }

  // === AI Planning API methods ===

  async analyzeWorkload(projectIds?: string[]): Promise<WorkloadAnalysis> {
    const body = projectIds ? { project_ids: projectIds } : {};
    return this.request<WorkloadAnalysis>("/api/ai/analyze-workload", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  async suggestTaskPriorities(
    projectId?: string,
  ): Promise<PrioritySuggestions> {
    const body = projectId ? { project_id: projectId } : {};
    return this.request<PrioritySuggestions>("/api/ai/suggest-priorities", {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  async generateGoalTaskDraft(
    request: GoalTaskDraftRequest,
  ): Promise<GoalTaskDraftResponse> {
    return this.request<GoalTaskDraftResponse>("/api/ai/goal-task-drafts", {
      method: "POST",
      body: JSON.stringify(request),
      enableFallback: false,
      maxRetries: 1,
      timeout: AI_DRAFT_REQUEST_TIMEOUT_MS,
    });
  }

  async startGoalTaskDraftJob(
    request: GoalTaskDraftRequest,
  ): Promise<GoalTaskDraftJobResponse> {
    return this.request<GoalTaskDraftJobResponse>(
      "/api/ai/goal-task-draft-jobs",
      {
        method: "POST",
        body: JSON.stringify(request),
        enableFallback: false,
        maxRetries: 1,
        timeout: AI_DRAFT_REQUEST_TIMEOUT_MS,
      },
    );
  }

  async getGoalTaskDraftJob(
    responseId: string,
  ): Promise<GoalTaskDraftJobStatusResponse> {
    return this.request<GoalTaskDraftJobStatusResponse>(
      `/api/ai/goal-task-draft-jobs/${encodeURIComponent(responseId)}`,
      {
        enableFallback: false,
        maxRetries: 1,
        timeout: AI_DRAFT_REQUEST_TIMEOUT_MS,
      },
    );
  }

  async applyGoalTaskDraft(
    request: GoalTaskDraftApplyRequest,
  ): Promise<GoalTaskDraftApplyResponse> {
    return this.request<GoalTaskDraftApplyResponse>(
      "/api/ai/apply-goal-task-draft",
      {
        method: "POST",
        body: JSON.stringify(request),
      },
    );
  }

  // === Capacity Triage API methods ===

  async getTriageSettings(): Promise<TriageCapacitySettings> {
    return this.request<TriageCapacitySettings>("/api/triage/settings");
  }

  async updateTriageSettings(
    settings: TriageCapacitySettingsUpdate,
  ): Promise<TriageCapacitySettings> {
    return this.request<TriageCapacitySettings>("/api/triage/settings", {
      method: "PUT",
      body: JSON.stringify(settings),
    });
  }

  // === Weekly rhythm (weekday template for daily notes) ===

  async getWeeklyRhythm(): Promise<WeeklyRhythm> {
    return this.request<WeeklyRhythm>("/api/weekly-rhythm");
  }

  async replaceWeeklyRhythm(
    blocks: WeeklyRhythmBlockInput[],
  ): Promise<WeeklyRhythm> {
    return this.request<WeeklyRhythm>("/api/weekly-rhythm", {
      method: "PUT",
      body: JSON.stringify({ blocks }),
    });
  }

  async listWeeklyNotes(
    query: WeeklyNoteListQuery = {},
  ): Promise<WeeklyNoteListResponse> {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== "") params.set(key, String(value));
    }
    return this.request<WeeklyNoteListResponse>(`/api/weekly-notes?${params}`);
  }

  async getWeekStartSettings(): Promise<WeekStartSettings> {
    return this.request<WeekStartSettings>("/api/user/settings/week-start");
  }

  async updateWeekStartSettings(
    settings: WeekStartSettings,
  ): Promise<WeekStartSettings> {
    return this.request<WeekStartSettings>("/api/user/settings/week-start", {
      method: "PUT",
      body: JSON.stringify(settings),
    });
  }

  /** The note of the week that contains `day` (any day of the week). */
  async getWeeklyNote(day: string): Promise<WeeklyNote> {
    return this.request<WeeklyNote>(`/api/weekly-notes/${day}`);
  }

  async updateWeeklyNote(
    weekStart: string,
    data: WeeklyNoteUpdate,
  ): Promise<WeeklyNote> {
    return this.request<WeeklyNote>(`/api/weekly-notes/${weekStart}`, {
      method: "PUT",
      body: JSON.stringify(data),
    });
  }

  async applyWeeklyRhythmToTriage(): Promise<TriageCapacitySettings> {
    return this.request<TriageCapacitySettings>(
      "/api/weekly-rhythm/apply-to-triage",
      { method: "POST" },
    );
  }

  async createTriageRun(request?: TriageRunCreateRequest): Promise<TriageRun> {
    const options: RequestInit = {
      method: "POST",
    };
    if (request !== undefined) {
      options.body = JSON.stringify(request);
    }
    return this.request<TriageRun>("/api/triage/runs", {
      ...options,
    });
  }

  async getLatestTriageRun(): Promise<TriageRun | null> {
    return this.request<TriageRun | null>("/api/triage/runs/latest");
  }

  async getTriageRun(runId: string): Promise<TriageRun> {
    return this.request<TriageRun>(`/api/triage/runs/${runId}`);
  }

  async overrideTriageItem(
    runId: string,
    itemId: string,
    request: TriageItemOverrideRequest,
  ): Promise<TriageRun> {
    return this.request<TriageRun>(
      `/api/triage/runs/${runId}/items/${itemId}`,
      {
        method: "PATCH",
        body: JSON.stringify(request),
      },
    );
  }

  async applyTriageRun(
    runId: string,
    request: TriageApplyRequest,
  ): Promise<TriageApplyResponse> {
    return this.request<TriageApplyResponse>(
      `/api/triage/runs/${runId}/apply`,
      {
        method: "POST",
        body: JSON.stringify(request),
      },
    );
  }

  // === Scheduling API methods ===

  /**
   * Optimizes daily schedule using constraint solver.
   *
   * @param scheduleRequest - Schedule optimization request
   * @returns Optimized schedule result
   */
  async optimizeDailySchedule(
    scheduleRequest: ScheduleRequest,
  ): Promise<ScheduleResult> {
    return this.request<ScheduleResult>("/api/schedule/daily", {
      method: "POST",
      body: JSON.stringify(scheduleRequest),
    });
  }

  async getDailySchedule(date: string): Promise<DailySchedule> {
    return this.request<DailySchedule>(`/api/schedule/daily/${date}/`);
  }

  async listDailyPlanDocuments(query: DailyPlanHistoryQuery = {}): Promise<DailyPlanHistoryResponse> {
    const params = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      if (value !== undefined && value !== "") params.set(key, String(value));
    }
    return this.request<DailyPlanHistoryResponse>(`/api/daily-plans?${params}`);
  }

  async getDailyPlanDocument(date: string): Promise<DailyPlanResponse> {
    return this.request<DailyPlanResponse>(`/api/daily-plans/${date}`);
  }

  async updateDailyPlanDocument(
    date: string,
    expectedRevision: number,
    document: DailyPlanDocumentV1,
  ): Promise<DailyPlanResponse> {
    return this.request<DailyPlanResponse>(`/api/daily-plans/${date}`, {
      method: "PUT",
      body: JSON.stringify({
        expected_revision: expectedRevision,
        document,
      }),
    });
  }

  async generateDailyPlanDocument(
    date: string,
    solverConfig?: SchedulerSolverConfig,
  ): Promise<DailyPlanResponse> {
    return this.request<DailyPlanResponse>(
      `/api/daily-plans/${date}/generate`,
      solverConfig
        ? {
            method: "POST",
            body: JSON.stringify({ solver_config: solverConfig }),
          }
        : { method: "POST" },
    );
  }

  async applyDailyPlanTaskAction(
    date: string,
    request: DailyPlanTaskActionRequest,
  ): Promise<DailyPlanTaskActionResponse> {
    return this.request<DailyPlanTaskActionResponse>(
      `/api/daily-plans/${date}/task-action`,
      { method: "POST", body: JSON.stringify(request) },
    );
  }

  async listDailySchedules(
    skip?: number,
    limit?: number,
  ): Promise<DailySchedule[]> {
    const params = new URLSearchParams();
    if (skip !== undefined) params.append("skip", skip.toString());
    if (limit !== undefined) params.append("limit", limit.toString());

    return this.request<DailySchedule[]>(
      `/api/schedule/daily/list?${params.toString()}`,
    );
  }

  async testScheduler(): Promise<TestSchedulerResponse> {
    return this.request<TestSchedulerResponse>("/api/schedule/test");
  }

  async getSchedulerTuningConfig(): Promise<SchedulerTuningConfig> {
    return this.request<SchedulerTuningConfig>("/api/schedule/tuning/config");
  }

  // === Log API methods ===

  /**
   * Fetches logs for a specific task.
   *
   * @param taskId - The task UUID
   * @param skip - Pagination offset (default: 0)
   * @param limit - Maximum results (default: 20)
   * @returns Array of Log objects
   */
  async getLogsByTask(
    taskId: string,
    skip: number = 0,
    limit: number = 20,
  ): Promise<Log[]> {
    return this.request<Log[]>(
      `/api/logs/task/${taskId}?skip=${skip}&limit=${limit}`,
    );
  }

  async getLogsBatch(
    taskIds: string[],
    skip: number = 0,
    limit: number = 20,
  ): Promise<Record<string, Log[]>> {
    if (taskIds.length === 0) {
      return {};
    }
    const taskIdsParam = taskIds.join(",");
    return this.request<Record<string, Log[]>>(
      `/api/logs/batch?task_ids=${taskIdsParam}&skip=${skip}&limit=${limit}`,
    );
  }

  async getLog(logId: string): Promise<Log> {
    return this.request<Log>(`/api/logs/${logId}/`);
  }

  async createLog(logData: LogCreate): Promise<Log> {
    return this.request<Log>("/api/logs/", {
      method: "POST",
      body: JSON.stringify(logData),
    });
  }

  async updateLog(logId: string, logData: LogUpdate): Promise<Log> {
    return this.request<Log>(`/api/logs/${logId}/`, {
      method: "PUT",
      body: JSON.stringify(logData),
    });
  }

  async deleteLog(logId: string): Promise<void> {
    return this.request<void>(`/api/logs/${logId}/`, {
      method: "DELETE",
    });
  }

  // === Progress API methods ===

  /**
   * Fetches progress data for a project.
   *
   * @param projectId - The project UUID
   * @returns Project progress metrics
   */
  async getProjectProgress(projectId: string): Promise<ProjectProgress> {
    return this.request<ProjectProgress>(`/api/progress/project/${projectId}/`);
  }

  async getGoalProgress(goalId: string): Promise<GoalProgress> {
    return this.request<GoalProgress>(`/api/progress/goal/${goalId}/`);
  }

  async getTaskProgress(taskId: string): Promise<TaskProgress> {
    return this.request<TaskProgress>(`/api/progress/task/${taskId}/`);
  }

  // === Timeline API methods ===

  /**
   * Fetches timeline data for a project.
   *
   * @param projectId - The project UUID
   * @param startDate - Optional filter start date
   * @param endDate - Optional filter end date
   * @param timeUnit - Time granularity (day, week, month)
   * @param sortOptions - Sorting configuration
   * @returns Project timeline data
   */
  async getProjectTimeline(
    projectId: string,
    startDate?: string,
    endDate?: string,
    timeUnit?: string,
    sortOptions?: SortOptions,
  ): Promise<ProjectTimelineData> {
    const params = new URLSearchParams();
    if (startDate) params.append("start_date", startDate);
    if (endDate) params.append("end_date", endDate);
    if (timeUnit) params.append("time_unit", timeUnit);
    if (sortOptions?.sortBy) params.append("sort_by", sortOptions.sortBy);
    if (sortOptions?.sortOrder)
      params.append("sort_order", sortOptions.sortOrder);

    return this.request<ProjectTimelineData>(
      `/api/timeline/projects/${projectId}/?${params.toString()}`,
    );
  }

  async getTimelineOverview(
    startDate?: string,
    endDate?: string,
  ): Promise<TimelineOverviewData> {
    const params = new URLSearchParams();
    if (startDate) params.append("start_date", startDate);
    if (endDate) params.append("end_date", endDate);

    return this.request<TimelineOverviewData>(
      `/api/timeline/overview?${params.toString()}`,
    );
  }

  // === Reports API methods ===

  /**
   * Generates a weekly progress report.
   *
   * @param weekStartDate - Start date of the week (YYYY-MM-DD)
   * @param projectIds - Optional project IDs to filter
   * @param includeNotes - Use project/goal/task notes as report context
   * @returns Weekly report data
   */
  async generateWeeklyReport(
    weekStartDate: string,
    projectIds?: string[],
    includeNotes = true,
  ): Promise<import("@/types/reports").WeeklyReportResponse> {
    const body: import("@/types/reports").WeeklyReportRequest = {
      week_start_date: weekStartDate,
      include_notes: includeNotes,
    };
    if (projectIds && projectIds.length > 0) {
      body.project_ids = projectIds;
    }
    return this.request<import("@/types/reports").WeeklyReportResponse>(
      "/api/reports/weekly",
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  }

  // === Work Sessions ===

  /**
   * Start a new work session for a task.
   * Only one active session per user is allowed.
   *
   * @param data - Session start data including task_id and planned_checkout_at
   * @returns The created work session
   */
  async startWorkSession(data: WorkSessionStartRequest): Promise<WorkSession> {
    return this.request<WorkSession>("/api/work-sessions/start", {
      method: "POST",
      body: JSON.stringify(data),
    });
  }

  /**
   * Checkout (end) the current active session.
   * Creates a log entry automatically.
   *
   * @param data - Checkout data including decision and optional KPT
   * @returns The updated session with generated log
   */
  async checkoutWorkSession(
    data: WorkSessionCheckoutRequest,
  ): Promise<WorkSessionWithReschedule> {
    return this.request<WorkSessionWithReschedule>(
      "/api/work-sessions/checkout",
      {
        method: "POST",
        body: JSON.stringify(data),
      },
    );
  }

  async switchWorkSession(
    data: WorkSessionSwitchRequest,
  ): Promise<WorkSessionSwitchResponse> {
    return this.request<WorkSessionSwitchResponse>("/api/work-sessions/switch", {
      method: "POST",
      body: JSON.stringify(data),
    });
  }

  async getWorkSessionResumeContext(
    taskId: string,
  ): Promise<WorkSessionResumeContext | null> {
    return this.request<WorkSessionResumeContext | null>(
      `/api/work-sessions/task/${taskId}/resume-context`,
    );
  }

  // === Reschedule API (Issue #227) ===

  /**
   * Get pending reschedule suggestions.
   *
   * @returns Array of pending reschedule suggestions
   */
  async getPendingRescheduleSuggestions(): Promise<RescheduleSuggestion[]> {
    return this.request<RescheduleSuggestion[]>("/api/reschedule/suggestions");
  }

  /**
   * Get a specific reschedule suggestion.
   *
   * @param suggestionId - The suggestion ID
   * @returns The reschedule suggestion
   */
  async getRescheduleSuggestion(
    suggestionId: string,
  ): Promise<RescheduleSuggestion> {
    return this.request<RescheduleSuggestion>(
      `/api/reschedule/suggestions/${suggestionId}`,
    );
  }

  /**
   * Accept a reschedule suggestion.
   *
   * @param suggestionId - The suggestion ID to accept
   * @param reason - Optional reason for accepting
   * @returns The updated suggestion
   */
  async acceptRescheduleSuggestion(
    suggestionId: string,
    reason?: string,
  ): Promise<RescheduleSuggestion> {
    const body: RescheduleDecisionRequest = reason ? { reason } : {};
    return this.request<RescheduleSuggestion>(
      `/api/reschedule/suggestions/${suggestionId}/accept`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  }

  /**
   * Reject a reschedule suggestion.
   *
   * @param suggestionId - The suggestion ID to reject
   * @param reason - Optional reason for rejecting
   * @returns The updated suggestion
   */
  async rejectRescheduleSuggestion(
    suggestionId: string,
    reason?: string,
  ): Promise<RescheduleSuggestion> {
    const body: RescheduleDecisionRequest = reason ? { reason } : {};
    return this.request<RescheduleSuggestion>(
      `/api/reschedule/suggestions/${suggestionId}/reject`,
      {
        method: "POST",
        body: JSON.stringify(body),
      },
    );
  }

  /**
   * Get reschedule decision history.
   *
   * @param limit - Maximum results (default: 50)
   * @returns Array of reschedule decisions
   */
  async getRescheduleDecisionHistory(
    limit: number = 50,
  ): Promise<RescheduleDecision[]> {
    return this.request<RescheduleDecision[]>(
      `/api/reschedule/decisions?limit=${limit}`,
    );
  }

  /**
   * Get the current active session for the authenticated user.
   *
   * @returns The active session or null if none exists
   */
  async getCurrentWorkSession(): Promise<WorkSession | null> {
    return this.request<WorkSession | null>("/api/work-sessions/current");
  }

  /**
   * Get session history for the authenticated user.
   *
   * @param skip - Pagination offset (default: 0)
   * @param limit - Maximum results (default: 20)
   * @returns Array of work sessions
   */
  async getWorkSessionHistory(
    skip: number = 0,
    limit: number = 20,
  ): Promise<WorkSession[]> {
    return this.request<WorkSession[]>(
      `/api/work-sessions/history?skip=${skip}&limit=${limit}`,
    );
  }

  /**
   * Get the user's work across tasks, newest first: every time log with the
   * Runner session it came from, and every session without a time log.
   *
   * @param skip - Pagination offset (default: 0)
   * @param limit - Maximum results (default: 50, at most 100)
   */
  async getWorkRecords(
    skip: number = 0,
    limit: number = 50,
  ): Promise<WorkRecordEntry[]> {
    return this.request<WorkRecordEntry[]>(
      `/api/work-sessions/records?skip=${skip}&limit=${limit}`,
    );
  }

  /**
   * Get sessions for a specific task.
   *
   * @param taskId - The task ID
   * @param skip - Pagination offset (default: 0)
   * @param limit - Maximum results (default: 20)
   * @returns Array of work sessions for the task
   */
  async getWorkSessionsByTask(
    taskId: string,
    skip: number = 0,
    limit: number = 20,
  ): Promise<WorkSession[]> {
    return this.request<WorkSession[]>(
      `/api/work-sessions/task/${taskId}?skip=${skip}&limit=${limit}`,
    );
  }

  /**
   * Update a work session's KPT fields.
   *
   * @param sessionId - The session ID to update
   * @param data - KPT update data
   * @returns The updated work session
   */
  async updateWorkSession(
    sessionId: string,
    data: WorkSessionUpdateRequest,
  ): Promise<WorkSession> {
    return this.request<WorkSession>(`/api/work-sessions/${sessionId}`, {
      method: "PUT",
      body: JSON.stringify(data),
    });
  }

  /**
   * Get unresponsive session for the authenticated user (Issue #228).
   * Returns the oldest unresponsive session that needs checkout.
   *
   * @returns Unresponsive session or null if none exists
   */
  async getUnresponsiveSession(): Promise<WorkSession | null> {
    return this.request<WorkSession | null>("/api/work-sessions/unresponsive");
  }

  /**
   * Pause the current active session.
   * Time spent while paused is not counted towards actual work time.
   *
   * @returns The paused work session
   */
  async pauseWorkSession(): Promise<WorkSession> {
    return this.request<WorkSession>("/api/work-sessions/pause", {
      method: "POST",
    });
  }

  /**
   * Resume a paused session.
   * Optionally extends planned_checkout_at by the pause duration.
   *
   * @param data - Resume options including extend_checkout flag
   * @returns The resumed work session
   */
  async resumeWorkSession(
    data: WorkSessionResumeRequest = {},
  ): Promise<WorkSession> {
    return this.request<WorkSession>("/api/work-sessions/resume", {
      method: "POST",
      body: JSON.stringify(data),
    });
  }

  // === Context Notes API methods ===

  /**
   * Get or create a note for a project.
   *
   * @param projectId - The project UUID
   * @param section - The project's overview (default) or its log
   * @returns The context note
   */
  async getProjectNote(
    projectId: string,
    section?: NoteSection,
  ): Promise<ContextNote> {
    return this.request<ContextNote>(noteUrl("projects", projectId, section));
  }

  /**
   * Update a project's note.
   *
   * @param projectId - The project UUID
   * @param data - Note update data
   * @param section - The project's overview (default) or its log
   * @returns The updated context note
   */
  async updateProjectNote(
    projectId: string,
    data: ContextNoteUpdate,
    section?: NoteSection,
  ): Promise<ContextNote> {
    return this.request<ContextNote>(noteUrl("projects", projectId, section), {
      method: "PUT",
      body: JSON.stringify(data),
    });
  }

  /**
   * Get or create a note for a goal.
   *
   * @param goalId - The goal UUID
   * @param section - The goal's overview (default) or its log
   * @returns The context note
   */
  async getGoalNote(
    goalId: string,
    section?: NoteSection,
  ): Promise<ContextNote> {
    return this.request<ContextNote>(noteUrl("goals", goalId, section));
  }

  /**
   * Update a goal's note.
   *
   * @param goalId - The goal UUID
   * @param data - Note update data
   * @param section - The goal's overview (default) or its log
   * @returns The updated context note
   */
  async updateGoalNote(
    goalId: string,
    data: ContextNoteUpdate,
    section?: NoteSection,
  ): Promise<ContextNote> {
    return this.request<ContextNote>(noteUrl("goals", goalId, section), {
      method: "PUT",
      body: JSON.stringify(data),
    });
  }

  /**
   * Get or create a note for a task.
   *
   * @param taskId - The task UUID
   * @param section - The task's overview (default) or its log
   * @returns The context note
   */
  async getTaskNote(
    taskId: string,
    section?: NoteSection,
  ): Promise<ContextNote> {
    return this.request<ContextNote>(noteUrl("tasks", taskId, section));
  }

  /**
   * Get a task's title and its note as Markdown, to paste into an AI chat.
   *
   * @param taskId - The task UUID
   * @returns The title and the note as Markdown ('' for a task without a note)
   */
  async getTaskNoteMarkdown(taskId: string): Promise<TaskNoteMarkdown> {
    return this.request<TaskNoteMarkdown>(`/api/notes/tasks/${taskId}/markdown`);
  }

  /**
   * Update a task's note.
   *
   * @param taskId - The task UUID
   * @param data - Note update data
   * @param section - The task's overview (default) or its log
   * @returns The updated context note
   */
  async updateTaskNote(
    taskId: string,
    data: ContextNoteUpdate,
    section?: NoteSection,
  ): Promise<ContextNote> {
    return this.request<ContextNote>(noteUrl("tasks", taskId, section), {
      method: "PUT",
      body: JSON.stringify(data),
    });
  }

  // === Context Export API methods ===

  /**
   * Attaches an image to the note of a project, goal or task.
   *
   * The image must already be shrunk (see `prepareNoteImage`): the API accepts
   * PNG, JPEG or WebP of at most 300 KB and 1600 px. The note is not changed;
   * the editor puts the returned id in it.
   */
  async uploadNoteAttachment(
    target: NoteAttachmentTarget,
    image: Blob,
    caption: string,
  ): Promise<NoteAttachment> {
    const form = new FormData();
    form.set("file", image, "image");
    form.set("caption", caption);
    return this.request<NoteAttachment>(
      `/api/notes/${target.type}s/${target.id}/attachments`,
      { method: "POST", body: form },
    );
  }

  /**
   * Signed URLs for the images a note refers to. Ids that are not the user's
   * own attachments are left out of the answer.
   */
  async getNoteAttachmentUrls(
    ids: string[],
  ): Promise<NoteAttachmentUrlsResponse> {
    return this.request<NoteAttachmentUrlsResponse>(
      "/api/notes/attachments/urls",
      { method: "POST", body: JSON.stringify({ ids }) },
    );
  }

  /** How much of the user's storage for note images is in use. */
  async getNoteAttachmentUsage(): Promise<NoteAttachmentUsage> {
    return this.request<NoteAttachmentUsage>("/api/notes/attachments/usage");
  }

  /**
   * Exports a project's or goal's notes, tasks, and work history as Markdown
   * that can be handed to an AI assistant as context.
   *
   * @param scope - Whether to export a project or a goal
   * @param id - The project or goal UUID
   * @param options - What to include in the export
   * @returns The Markdown document and a suggested filename
   */
  async getContextExport(
    scope: ContextExportScope,
    id: string,
    options: ContextExportOptions,
  ): Promise<ContextExportResponse> {
    const collection = scope === "project" ? "projects" : "goals";
    return this.request<ContextExportResponse>(
      `/api/context-export/${collection}/${encodeURIComponent(id)}?${buildContextExportQuery(options)}`,
    );
  }

  // === Quick Tasks API methods ===

  /**
   * Fetches all quick tasks (unclassified tasks) for the authenticated user.
   *
   * @param skip - Pagination offset (default: 0)
   * @param limit - Maximum results (default: 50)
   * @param sortOptions - Sorting configuration
   * @param status - Optional status filter (a list matches any of the statuses)
   * @returns Array of QuickTask objects
   */
  async getQuickTasks(
    skip: number = 0,
    limit: number = 50,
    sortOptions?: SortOptions,
    status?: TaskStatus | TaskStatus[],
  ): Promise<QuickTask[]> {
    const params = new URLSearchParams({
      skip: skip.toString(),
      limit: limit.toString(),
    });

    if (sortOptions?.sortBy) {
      params.set("sort_by", sortOptions.sortBy);
    }
    if (sortOptions?.sortOrder) {
      params.set("sort_order", sortOptions.sortOrder);
    }
    const statuses = Array.isArray(status) ? status : status ? [status] : [];
    for (const value of statuses) {
      params.append("status", value);
    }

    return this.request<QuickTask[]>(`/api/quick-tasks/?${params.toString()}`);
  }

  /**
   * Get a specific quick task by ID.
   *
   * @param taskId - The quick task UUID
   * @returns The QuickTask object
   */
  async getQuickTask(taskId: string): Promise<QuickTask> {
    return this.request<QuickTask>(`/api/quick-tasks/${taskId}/`);
  }

  /**
   * Create a new quick task (unclassified task).
   *
   * @param taskData - Quick task creation data
   * @returns The created QuickTask object
   */
  async createQuickTask(taskData: QuickTaskCreate): Promise<QuickTask> {
    return this.request<QuickTask>("/api/quick-tasks/", {
      method: "POST",
      body: JSON.stringify(taskData),
    });
  }

  /**
   * Update a quick task.
   *
   * @param taskId - The quick task UUID
   * @param taskData - Quick task update data
   * @returns The updated QuickTask object
   */
  async updateQuickTask(
    taskId: string,
    taskData: QuickTaskUpdate,
  ): Promise<QuickTask> {
    return this.request<QuickTask>(`/api/quick-tasks/${taskId}/`, {
      method: "PUT",
      body: JSON.stringify(taskData),
    });
  }

  /**
   * Delete a quick task.
   *
   * @param taskId - The quick task UUID
   */
  async deleteQuickTask(taskId: string): Promise<void> {
    return this.request<void>(`/api/quick-tasks/${taskId}/`, {
      method: "DELETE",
    });
  }

  /**
   * Convert a quick task to a regular task by assigning it to a goal.
   * The quick task will be deleted and a new regular task will be created.
   *
   * @param taskId - The quick task UUID to convert
   * @param goalId - The target goal UUID
   * @returns The newly created Task object
   */
  async convertQuickTaskToTask(taskId: string, goalId: string): Promise<Task> {
    const convertData: QuickTaskConvertRequest = { goal_id: goalId };
    const task = await this.request<RawTask>(
      `/api/quick-tasks/${taskId}/convert`,
      {
        method: "POST",
        body: JSON.stringify(convertData),
      },
    );
    return normalizeTask(task);
  }

  // === Agent Token API methods ===

  async getAgentTokens(): Promise<AgentToken[]> {
    return this.request<AgentToken[]>("/api/user/agent-tokens");
  }

  async createAgentToken(
    tokenData: AgentTokenCreate,
  ): Promise<AgentTokenCreated> {
    return this.request<AgentTokenCreated>("/api/user/agent-tokens", {
      method: "POST",
      body: JSON.stringify(tokenData),
    });
  }

  async revokeAgentToken(tokenId: string): Promise<void> {
    return this.request<void>(`/api/user/agent-tokens/${tokenId}`, {
      method: "DELETE",
    });
  }

  async getAgentTokenScopes(): Promise<AgentScopeCatalog> {
    const catalog = await this.request<AgentScopeCatalog>(
      "/api/user/agent-tokens/scopes",
    );
    // An API that predates the preset catalog returns a bare array.
    if (!Array.isArray(catalog?.scopes) || !Array.isArray(catalog?.presets)) {
      throw new Error("Unexpected scope catalog response");
    }
    return catalog;
  }

  async getAgentTokenAuditLogs(
    tokenId: string,
    limit: number,
  ): Promise<AgentAuditLog[]> {
    return this.request<AgentAuditLog[]>(
      `/api/user/agent-tokens/${tokenId}/audit-logs?limit=${limit}`,
    );
  }

  // === Agent proposals ===

  async getProposals(
    filters: ProposalListFilters,
  ): Promise<ProposalListResponse> {
    const params = new URLSearchParams({ status: filters.status });
    if (filters.kind !== undefined) params.append("kind", filters.kind);
    if (filters.project_id !== undefined)
      params.append("project_id", filters.project_id);
    if (filters.limit !== undefined)
      params.append("limit", String(filters.limit));
    if (filters.offset !== undefined)
      params.append("offset", String(filters.offset));
    return this.request<ProposalListResponse>(
      `/api/proposals?${params.toString()}`,
    );
  }

  async getProposalSummary(): Promise<ProposalSummary> {
    return this.request<ProposalSummary>("/api/proposals/summary");
  }

  async getProposal(proposalId: string): Promise<Proposal> {
    return this.request<Proposal>(`/api/proposals/${proposalId}`);
  }

  async acceptProposal(
    proposalId: string,
    body: ProposalAcceptRequest,
  ): Promise<Proposal> {
    return this.request<Proposal>(`/api/proposals/${proposalId}/accept`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  async rejectProposal(
    proposalId: string,
    body: ProposalRejectRequest,
  ): Promise<Proposal> {
    return this.request<Proposal>(`/api/proposals/${proposalId}/reject`, {
      method: "POST",
      body: JSON.stringify(body),
    });
  }

  // === Agent runs ===

  async getAgentRuns(
    filters: AgentRunListFilters,
  ): Promise<AgentRunListResponse> {
    const params = new URLSearchParams();
    for (const status of filters.status ?? []) params.append("status", status);
    if (filters.task_id !== undefined) params.append("task_id", filters.task_id);
    if (filters.project_id !== undefined)
      params.append("project_id", filters.project_id);
    if (filters.limit !== undefined)
      params.append("limit", String(filters.limit));
    if (filters.offset !== undefined)
      params.append("offset", String(filters.offset));
    const query = params.toString();
    return this.request<AgentRunListResponse>(
      `/api/agent-runs${query && `?${query}`}`,
    );
  }

  async getAgentRunSummary(): Promise<AgentRunsWaiting> {
    return this.request<AgentRunsWaiting>("/api/agent-runs/summary");
  }

  async getAgentRun(runId: string): Promise<AgentRunDetail> {
    return this.request<AgentRunDetail>(`/api/agent-runs/${encodeURIComponent(runId)}`);
  }

  /** What a run on the task would be given to read, to show before sending. */
  async getAgentRunContext(taskId: string): Promise<AgentRunContextPreview> {
    return this.request<AgentRunContextPreview>(
      `/api/agent-runs/context?task_id=${encodeURIComponent(taskId)}`,
    );
  }

  /** The key makes a request sent twice one run. */
  async createAgentRun(
    body: AgentRunCreateRequest,
    idempotencyKey: string,
  ): Promise<AgentRunDetail> {
    return this.request<AgentRunDetail>("/api/agent-runs", {
      method: "POST",
      headers: { "Idempotency-Key": idempotencyKey },
      body: JSON.stringify(body),
    });
  }

  async actOnAgentRun(
    runId: string,
    action: "feedback" | "resume" | "accept" | "cancel",
    body?: object,
  ): Promise<AgentRunDetail> {
    return this.request<AgentRunDetail>(`/api/agent-runs/${encodeURIComponent(runId)}/${action}`, {
      method: "POST",
      ...(body && { body: JSON.stringify(body) }),
    });
  }

  async getAgentWorkers(): Promise<{ items: AgentWorker[] }> {
    return this.request<{ items: AgentWorker[] }>("/api/agent-workers");
  }
}

export const apiClient = new ApiClient();

// === Convenience API wrappers ===

export const dashboardApi = {
  getRecentItems: (limit?: number) => apiClient.getRecentDashboardItems(limit),
};

/**
 * Project API convenience wrapper.
 * Provides simplified methods for project CRUD operations.
 */
export const projectsApi = {
  getAll: (skip?: number, limit?: number, sortOptions?: SortOptions) =>
    apiClient.getProjects(skip, limit, sortOptions),
  getById: (id: string) => apiClient.getProject(id),
  create: (data: ProjectCreate) => apiClient.createProject(data),
  update: (id: string, data: ProjectUpdate) =>
    apiClient.updateProject(id, data),
  delete: (id: string) => apiClient.deleteProject(id),
};

/**
 * Goals API convenience wrapper.
 * Provides methods for goal CRUD and dependency operations.
 */
export const goalsApi = {
  getByProject: (
    projectId: string,
    skip?: number,
    limit?: number,
    sortOptions?: SortOptions,
  ) => apiClient.getGoalsByProject(projectId, skip, limit, sortOptions),
  getById: (id: string) => apiClient.getGoal(id),
  create: (data: GoalCreate) => apiClient.createGoal(data),
  update: (id: string, data: GoalUpdate) => apiClient.updateGoal(id, data),
  delete: (id: string) => apiClient.deleteGoal(id),
  addDependency: (data: GoalDependencyCreate) =>
    apiClient.addGoalDependency(data),
  getDependencies: (goalId: string) => apiClient.getGoalDependencies(goalId),
  deleteDependency: (dependencyId: string) =>
    apiClient.deleteGoalDependency(dependencyId),
};

/**
 * Tasks API convenience wrapper.
 * Provides methods for task CRUD and dependency operations.
 */
export const tasksApi = {
  getWorkspace: (filters?: TaskWorkspaceFilters) =>
    apiClient.getTaskWorkspace(filters),
  getRecommendations: () => apiClient.getTaskRecommendations(),
  previewBulk: (mutations: BulkTaskMutation[]) =>
    apiClient.previewBulkTaskChanges(mutations),
  applyBulk: (request: BulkTaskApplyRequest) =>
    apiClient.applyBulkTaskChanges(request),
  previewNaturalLanguage: (instruction: string, taskIds: string[]) =>
    apiClient.previewNaturalLanguageTaskChanges(instruction, taskIds),
  getSummary: (
    filters?: Pick<TaskWorkspaceFilters, "projectId" | "goalId" | "search">,
  ) => apiClient.getTaskWorkspaceSummary(filters),
  getDependencyGraph: (filters?: TaskWorkspaceFilters) =>
    apiClient.getTaskDependencyGraph(filters),
  getDependencyContext: (taskId: string) =>
    apiClient.getTaskDependencyContext(taskId),
  getByGoal: (
    goalId: string,
    skip?: number,
    limit?: number,
    sortOptions?: SortOptions,
  ) => apiClient.getTasksByGoal(goalId, skip, limit, sortOptions),
  getByProject: (
    projectId: string,
    skip?: number,
    limit?: number,
    sortOptions?: SortOptions,
  ) => apiClient.getTasksByProject(projectId, skip, limit, sortOptions),
  getById: (id: string) => apiClient.getTask(id),
  create: (data: TaskCreate) => apiClient.createTask(data),
  update: (id: string, data: TaskUpdate) => apiClient.updateTask(id, data),
  delete: (id: string) => apiClient.deleteTask(id),
  addDependency: (taskId: string, dependsOnTaskId: string) =>
    apiClient.addTaskDependency(taskId, dependsOnTaskId),
  getDependencies: (taskId: string) => apiClient.getTaskDependencies(taskId),
  deleteDependency: (taskId: string, dependencyId: string) =>
    apiClient.deleteTaskDependency(taskId, dependencyId),
};

/**
 * AI Planning API convenience wrapper.
 * Provides methods for AI-powered task planning and workload analysis.
 */
export const aiPlanningApi = {
  analyzeWorkload: (projectIds?: string[]) =>
    apiClient.analyzeWorkload(projectIds),
  suggestPriorities: (projectId?: string) =>
    apiClient.suggestTaskPriorities(projectId),
  generateGoalTaskDraft: (request: GoalTaskDraftRequest) =>
    apiClient.generateGoalTaskDraft(request),
  startGoalTaskDraftJob: (request: GoalTaskDraftRequest) =>
    apiClient.startGoalTaskDraftJob(request),
  getGoalTaskDraftJob: (responseId: string) =>
    apiClient.getGoalTaskDraftJob(responseId),
  applyGoalTaskDraft: (request: GoalTaskDraftApplyRequest) =>
    apiClient.applyGoalTaskDraft(request),
};

/**
 * Capacity triage API convenience wrapper.
 * Provides methods for capacity settings, review runs, overrides, and apply.
 */
export const triageApi = {
  getSettings: () => apiClient.getTriageSettings(),
  updateSettings: (settings: TriageCapacitySettingsUpdate) =>
    apiClient.updateTriageSettings(settings),
  createRun: (request?: TriageRunCreateRequest) =>
    apiClient.createTriageRun(request),
  getLatestRun: () => apiClient.getLatestTriageRun(),
  getRun: (runId: string) => apiClient.getTriageRun(runId),
  overrideItem: (
    runId: string,
    itemId: string,
    request: TriageItemOverrideRequest,
  ) => apiClient.overrideTriageItem(runId, itemId, request),
  applyRun: (runId: string, request: TriageApplyRequest) =>
    apiClient.applyTriageRun(runId, request),
};

/**
 * Scheduling API convenience wrapper.
 * Provides methods for daily schedule optimization.
 */
export const schedulingApi = {
  optimizeDaily: (request: ScheduleRequest) =>
    apiClient.optimizeDailySchedule(request),
  getByDate: (date: string) => apiClient.getDailySchedule(date),
  list: (skip?: number, limit?: number) =>
    apiClient.listDailySchedules(skip, limit),
  test: () => apiClient.testScheduler(),
  getTuningConfig: () => apiClient.getSchedulerTuningConfig(),
};

/**
 * Weekly rhythm: the weekday template daily notes start from.
 */
export const weeklyRhythmApi = {
  get: () => apiClient.getWeeklyRhythm(),
  replace: (blocks: WeeklyRhythmBlockInput[]) =>
    apiClient.replaceWeeklyRhythm(blocks),
  applyToTriage: () => apiClient.applyWeeklyRhythmToTriage(),
};

/**
 * Weekly notes: one free-form note per week. Read by any day of the week;
 * saved to the week's first day.
 */
export const weeklyNotesApi = {
  list: (query?: WeeklyNoteListQuery) => apiClient.listWeeklyNotes(query),
  get: (day: string) => apiClient.getWeeklyNote(day),
  update: (weekStart: string, data: WeeklyNoteUpdate) =>
    apiClient.updateWeeklyNote(weekStart, data),
};

/**
 * The weekday the user's weeks start on (settings page); weekly notes use it.
 */
export const weekStartApi = {
  get: () => apiClient.getWeekStartSettings(),
  update: (settings: WeekStartSettings) => apiClient.updateWeekStartSettings(settings),
};

export const dailyPlansApi = {
  list: (query?: DailyPlanHistoryQuery) => apiClient.listDailyPlanDocuments(query),
  get: (date: string) => apiClient.getDailyPlanDocument(date),
  update: (
    date: string,
    expectedRevision: number,
    document: DailyPlanDocumentV1,
  ) => apiClient.updateDailyPlanDocument(date, expectedRevision, document),
  generate: (date: string, solverConfig?: SchedulerSolverConfig) =>
    apiClient.generateDailyPlanDocument(date, solverConfig),
  applyTaskAction: (date: string, request: DailyPlanTaskActionRequest) =>
    apiClient.applyDailyPlanTaskAction(date, request),
};

/**
 * Logs API convenience wrapper.
 * Provides methods for work log CRUD operations.
 */
export const logsApi = {
  getByTask: (taskId: string, skip?: number, limit?: number) =>
    apiClient.getLogsByTask(taskId, skip, limit),
  getBatch: (taskIds: string[], skip?: number, limit?: number) =>
    apiClient.getLogsBatch(taskIds, skip, limit),
  getById: (id: string) => apiClient.getLog(id),
  create: (data: LogCreate) => apiClient.createLog(data),
  update: (id: string, data: LogUpdate) => apiClient.updateLog(id, data),
  delete: (id: string) => apiClient.deleteLog(id),
};

/**
 * Progress API convenience wrapper.
 * Provides methods for fetching progress metrics.
 */
export const progressApi = {
  getProject: (projectId: string) => apiClient.getProjectProgress(projectId),
  getGoal: (goalId: string) => apiClient.getGoalProgress(goalId),
  getTask: (taskId: string) => apiClient.getTaskProgress(taskId),
};

/**
 * Timeline API convenience wrapper.
 * Provides methods for timeline visualization data.
 */
export const timelineApi = {
  getProjectTimeline: (
    projectId: string,
    startDate?: string,
    endDate?: string,
    timeUnit?: string,
    sortOptions?: SortOptions,
  ) =>
    apiClient.getProjectTimeline(
      projectId,
      startDate,
      endDate,
      timeUnit,
      sortOptions,
    ),
  getOverview: (startDate?: string, endDate?: string) =>
    apiClient.getTimelineOverview(startDate, endDate),
};

/**
 * Reports API convenience wrapper.
 * Provides methods for generating progress reports.
 */
export const reportsApi = {
  generateWeeklyReport: (
    weekStartDate: string,
    projectIds?: string[],
    includeNotes?: boolean,
  ) => apiClient.generateWeeklyReport(weekStartDate, projectIds, includeNotes),
};

/**
 * Work Sessions API convenience wrapper.
 * Provides methods for Runner/Focus mode session management.
 */
export const workSessionsApi = {
  start: (data: WorkSessionStartRequest) => apiClient.startWorkSession(data),
  checkout: (data: WorkSessionCheckoutRequest) =>
    apiClient.checkoutWorkSession(data),
  switch: (data: WorkSessionSwitchRequest) => apiClient.switchWorkSession(data),
  getResumeContext: (taskId: string) =>
    apiClient.getWorkSessionResumeContext(taskId),
  getCurrent: () => apiClient.getCurrentWorkSession(),
  getHistory: (skip?: number, limit?: number) =>
    apiClient.getWorkSessionHistory(skip, limit),
  getRecords: (skip?: number, limit?: number) =>
    apiClient.getWorkRecords(skip, limit),
  getByTask: (taskId: string, skip?: number, limit?: number) =>
    apiClient.getWorkSessionsByTask(taskId, skip, limit),
  update: (sessionId: string, data: WorkSessionUpdateRequest) =>
    apiClient.updateWorkSession(sessionId, data),
  getUnresponsive: () => apiClient.getUnresponsiveSession(),
  pause: () => apiClient.pauseWorkSession(),
  resume: (data?: WorkSessionResumeRequest) =>
    apiClient.resumeWorkSession(data),
};

/**
 * Reschedule API convenience wrapper (Issue #227).
 * Provides methods for managing reschedule suggestions.
 */
export const rescheduleApi = {
  getPendingSuggestions: () => apiClient.getPendingRescheduleSuggestions(),
  getSuggestion: (suggestionId: string) =>
    apiClient.getRescheduleSuggestion(suggestionId),
  acceptSuggestion: (suggestionId: string, reason?: string) =>
    apiClient.acceptRescheduleSuggestion(suggestionId, reason),
  rejectSuggestion: (suggestionId: string, reason?: string) =>
    apiClient.rejectRescheduleSuggestion(suggestionId, reason),
  getDecisionHistory: (limit?: number) =>
    apiClient.getRescheduleDecisionHistory(limit),
};

/**
 * Context Notes API convenience wrapper.
 * Provides methods for managing rich text notes on projects, goals, and tasks.
 */
export const notesApi = {
  getProjectNote: (projectId: string, section?: NoteSection) =>
    apiClient.getProjectNote(projectId, section),
  updateProjectNote: (
    projectId: string,
    data: ContextNoteUpdate,
    section?: NoteSection,
  ) => apiClient.updateProjectNote(projectId, data, section),
  getGoalNote: (goalId: string, section?: NoteSection) =>
    apiClient.getGoalNote(goalId, section),
  updateGoalNote: (
    goalId: string,
    data: ContextNoteUpdate,
    section?: NoteSection,
  ) => apiClient.updateGoalNote(goalId, data, section),
  getTaskNote: (taskId: string, section?: NoteSection) =>
    apiClient.getTaskNote(taskId, section),
  getTaskNoteMarkdown: (taskId: string) =>
    apiClient.getTaskNoteMarkdown(taskId),
  updateTaskNote: (
    taskId: string,
    data: ContextNoteUpdate,
    section?: NoteSection,
  ) => apiClient.updateTaskNote(taskId, data, section),
  uploadAttachment: (
    target: NoteAttachmentTarget,
    image: Blob,
    caption: string,
  ) => apiClient.uploadNoteAttachment(target, image, caption),
  getAttachmentUrls: (ids: string[]) => apiClient.getNoteAttachmentUrls(ids),
  getAttachmentUsage: () => apiClient.getNoteAttachmentUsage(),
};

/**
 * Context Export API convenience wrapper.
 * Provides Markdown exports of project/goal context for AI assistants.
 */
export const contextExportApi = {
  get: (
    scope: ContextExportScope,
    id: string,
    options: ContextExportOptions,
  ) => apiClient.getContextExport(scope, id, options),
};

/**
 * Quick Tasks API convenience wrapper.
 * Provides methods for managing unclassified tasks that don't belong to any project/goal.
 */
export const quickTasksApi = {
  getAll: (
    skip?: number,
    limit?: number,
    sortOptions?: SortOptions,
    status?: TaskStatus | TaskStatus[],
  ) => apiClient.getQuickTasks(skip, limit, sortOptions, status),
  getById: (taskId: string) => apiClient.getQuickTask(taskId),
  create: (taskData: QuickTaskCreate) => apiClient.createQuickTask(taskData),
  update: (taskId: string, taskData: QuickTaskUpdate) =>
    apiClient.updateQuickTask(taskId, taskData),
  delete: (taskId: string) => apiClient.deleteQuickTask(taskId),
  convertToTask: (taskId: string, goalId: string) =>
    apiClient.convertQuickTaskToTask(taskId, goalId),
};

/**
 * Agent Tokens API convenience wrapper.
 * Provides methods for managing scoped agent tokens and reading their audit logs.
 */
export const agentTokensApi = {
  getAll: () => apiClient.getAgentTokens(),
  create: (tokenData: AgentTokenCreate) => apiClient.createAgentToken(tokenData),
  revoke: (tokenId: string) => apiClient.revokeAgentToken(tokenId),
  getScopes: () => apiClient.getAgentTokenScopes(),
  getAuditLogs: (tokenId: string, limit: number) =>
    apiClient.getAgentTokenAuditLogs(tokenId, limit),
};

/**
 * Proposals API convenience wrapper.
 * Provides methods for the agent proposal inbox.
 */
export const proposalsApi = {
  list: (filters: ProposalListFilters) => apiClient.getProposals(filters),
  summary: () => apiClient.getProposalSummary(),
  get: (proposalId: string) => apiClient.getProposal(proposalId),
  accept: (proposalId: string, body: ProposalAcceptRequest) =>
    apiClient.acceptProposal(proposalId, body),
  reject: (proposalId: string, body: ProposalRejectRequest) =>
    apiClient.rejectProposal(proposalId, body),
};

/**
 * Agent runs API convenience wrapper.
 * Provides methods for asking a worker on the user's PC to run an agent.
 */
export const agentRunsApi = {
  list: (filters: AgentRunListFilters) => apiClient.getAgentRuns(filters),
  summary: () => apiClient.getAgentRunSummary(),
  get: (runId: string) => apiClient.getAgentRun(runId),
  context: (taskId: string) => apiClient.getAgentRunContext(taskId),
  create: (body: AgentRunCreateRequest, idempotencyKey: string) =>
    apiClient.createAgentRun(body, idempotencyKey),
  feedback: (runId: string, message: string) =>
    apiClient.actOnAgentRun(runId, "feedback", { message }),
  resume: (runId: string, body: AgentRunResumeRequest) =>
    apiClient.actOnAgentRun(runId, "resume", body),
  accept: (runId: string, body: AgentRunAcceptRequest) =>
    apiClient.actOnAgentRun(runId, "accept", body),
  cancel: (runId: string) => apiClient.actOnAgentRun(runId, "cancel"),
  workers: () => apiClient.getAgentWorkers(),
};

// === Helper functions ===

// Export helper function for getting secure API URL
export const getSecureApiUrl = (): string => {
  const baseUrl = getApiEndpoint();
  const secureUrl = ensureHttps(baseUrl);
  safeLog("debug", `🔗 getSecureApiUrl: ${baseUrl} -> ${secureUrl}`);
  return secureUrl;
};

// Export helper function for getting properly constructed API URL for fetch calls
export const getApiUrl = (): string => {
  const baseUrl = getApiEndpoint();
  safeLog("debug", `🔒 getApiUrl: returning ${baseUrl}`);
  return baseUrl;
};

// Secure fetch wrapper that enforces HTTPS and includes fallback functionality
export const secureFetch = async (
  endpoint: string,
  options: RequestInit = {},
): Promise<Response> => {
  safeLog("debug", `🛡️ secureFetch called for endpoint: ${endpoint}`);

  // Use the enhanced fetch with fallback
  return fetchWithFallback(endpoint, {
    ...options,
    headers: {
      ...options.headers,
      "Upgrade-Insecure-Requests": "1",
    },
    timeout: appConfig.api.timeout,
    maxRetries: appConfig.api.retryAttempts,
    retryDelay: appConfig.api.retryDelay,
  });
};
