export type User = {
  id: number
  full_name: string
  email: string
  is_active: boolean
  created_at: string
}

export type DashboardOverview = {
  total_projects: number
  active_deployments: number
  running_applications: number
  failed_deployments: number
  cluster_status: 'NOT_CONNECTED' | string
}

export type Project = {
  id: number
  name: string
  description?: string
  repository_url?: string
  branch?: string
  status: string
  created_at: string
}

export type Activity = {
  id: string
  title: string
  detail: string
  type: string
  timestamp: string
}

export type GitHubStatus = {
  configured: boolean
  connected: boolean
  github_username: string | null
  github_user_id?: number | null
  connected_at?: string | null
  repository_count: number
}

export type GitHubRepository = {
  id: number
  name: string
  full_name: string
  owner: string
  description: string | null
  language: string | null
  private: boolean
  default_branch: string
  clone_url: string | null
  html_url: string | null
  updated_at: string | null
  selected_branch?: string | null
  project_id?: number | null
}

export type GitHubBranch = { name: string; commit_sha: string; protected: boolean }

export type RepositoryService = {
  id: number
  service_name: string
  service_path: string
  language: string | null
  framework: string | null
  build_tool: string | null
  dockerfile_path: string | null
  entry_point: string | null
  port: number | null
  detection_confidence: number
  detection_evidence: Record<string, unknown>
}

export type RepositoryAnalysis = {
  id: number
  status: 'pending' | 'running' | 'completed' | 'failed'
  detected_languages: string[]
  detected_frameworks: string[]
  build_tools: string[]
  has_dockerfile: boolean
  has_docker_compose: boolean
  has_github_actions: boolean
  project_structure: { path: string; type: string }[]
  analysis_result: { has_kubernetes?: boolean; has_terraform?: boolean; [key: string]: unknown }
  error_message: string | null
  analyzed_at: string | null
  created_at: string
  services: RepositoryService[]
}

export type RepositoryDetails = {
  repository: GitHubRepository & { connection_id: number; connected_at: string | null }
  latest_analysis: RepositoryAnalysis | null
}

export type DockerfileConfiguration = {
  id: number
  repository_connection_id: number
  repository_analysis_id: number | null
  repository_service_id: number | null
  dockerfile_path: string
  dockerfile_name: string
  build_context_path: string
  service_name: string
  branch_name: string
  source_type: 'EXISTING' | 'GENERATED' | 'IMPROVED' | 'EDITED'
  status: string
  version: number
  dockerfile_content: string
  file_size_bytes: number
  repository_blob_sha: string | null
  repository_commit_sha: string | null
  is_orbit_managed: boolean
  is_selected: boolean
  selected_at: string | null
  validation_status: 'NOT_VALIDATED' | 'PASSED' | 'WARNING' | 'FAILED'
  validation_result: { status?: string; errors?: string[]; warnings?: string[]; info?: string[]; build_performed?: boolean; docker_cli_available?: boolean }
  validation_at: string | null
  created_at: string
  updated_at: string
}
