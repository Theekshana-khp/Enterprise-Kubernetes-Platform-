import json
import posixpath
import re
from collections import defaultdict
from typing import Any

from app.models.github import ConnectedRepository, GitHubConnection
from app.services.github_service import repository_file, repository_tree

MAX_TREE_ENTRIES = 10000
MAX_INSPECTED_FILES = 80
MAX_FILE_BYTES = 100_000

MANIFESTS = {"package.json", "pom.xml", "build.gradle", "build.gradle.kts", "requirements.txt", "pyproject.toml", "go.mod", "Cargo.toml", "composer.json"}
LANGUAGE_BY_FILE = {".py": "Python", ".java": "Java", ".js": "JavaScript", ".jsx": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript", ".go": "Go", ".php": "PHP", ".rb": "Ruby", ".cs": "C#", ".cpp": "C++", ".cc": "C++", ".cxx": "C++", ".rs": "Rust"}


def _root(path: str) -> str:
    return posixpath.dirname(path)


def _deps(name: str, content: str) -> set[str]:
    if name == "package.json":
        try:
            data = json.loads(content)
            return set((data.get("dependencies") or {})) | set((data.get("devDependencies") or {}))
        except json.JSONDecodeError:
            return set()
    return set(re.findall(r"(?im)(?:implementation|require|require-dev|dependencies|project)\s*[^\n]*?([A-Za-z][A-Za-z0-9_.-]+)", content)) | set(re.findall(r"(?im)^\s*([A-Za-z][A-Za-z0-9_.-]+)(?:==|>=|\s)", content))


def _framework(manifest: str, dependencies: set[str], content: str) -> str | None:
    names = {item.lower() for item in dependencies}
    checks = [("next", "Next.js"), ("react", "React"), ("vue", "Vue"), ("@angular/core", "Angular"), ("@nestjs/core", "NestJS"), ("express", "Express.js"), ("spring-boot", "Spring Boot"), ("fastapi", "FastAPI"), ("django", "Django"), ("flask", "Flask"), ("laravel", "Laravel"), ("microsoft.aspnetcore", "ASP.NET Core")]
    for key, label in checks:
        if key in names or any(key in name for name in names):
            return label
    if manifest in {"pom.xml", "build.gradle", "build.gradle.kts"} and "org.springframework.boot" in content:
        return "Spring Boot"
    return None


def _language(files: list[str], manifest: str) -> str | None:
    extensions = [LANGUAGE_BY_FILE.get(posixpath.splitext(path)[1].lower()) for path in files]
    extensions = [item for item in extensions if item]
    if manifest in {"package.json"}:
        return "TypeScript" if any(path.endswith((".ts", ".tsx")) for path in files) else "JavaScript"
    if manifest in {"requirements.txt", "pyproject.toml"}: return "Python"
    if manifest in {"pom.xml", "build.gradle", "build.gradle.kts"}: return "Java"
    if manifest == "go.mod": return "Go"
    if manifest == "Cargo.toml": return "Rust"
    if manifest == "composer.json": return "PHP"
    return max(set(extensions), key=extensions.count) if extensions else None


def _build_tool(manifest: str | None) -> str | None:
    return {"package.json": "npm", "pom.xml": "Maven", "build.gradle": "Gradle", "build.gradle.kts": "Gradle", "requirements.txt": "pip", "pyproject.toml": "Poetry/uv", "go.mod": "Go modules", "Cargo.toml": "Cargo", "composer.json": "Composer"}.get(manifest or "")


def analyze_repository(repository: ConnectedRepository, connection: GitHubConnection) -> dict[str, Any]:
    branch = repository.selected_branch
    tree_data = repository_tree(connection, repository.owner, repository.name, branch)
    entries = [item for item in (tree_data.get("tree") or []) if item.get("type") == "blob"][:MAX_TREE_ENTRIES]
    paths = [item["path"] for item in entries]
    path_set = set(paths)
    relevant = [path for path in paths if posixpath.basename(path) in MANIFESTS or posixpath.basename(path).lower() in {"dockerfile", "docker-compose.yml", "compose.yaml", "chart.yaml"} or path.startswith(".github/workflows/") or path.endswith((".csproj", ".tf")) or "/k8s/" in f"/{path.lower()}/" or "/kubernetes/" in f"/{path.lower()}/"]
    relevant = sorted(relevant, key=lambda item: (0 if posixpath.basename(item) in MANIFESTS else 1, len(item)))[:MAX_INSPECTED_FILES]
    contents: dict[str, str] = {}
    for path in relevant:
        content = repository_file(connection, repository.owner, repository.name, path, branch)
        if content is not None and len(content.encode("utf-8")) <= MAX_FILE_BYTES:
            contents[path] = content

    structure = [{"path": path, "type": "directory" if item.get("type") == "tree" else "file"} for path, item in ((item["path"], item) for item in (tree_data.get("tree") or [])[:MAX_TREE_ENTRIES])]
    languages: set[str] = set()
    frameworks: set[str] = set()
    tools: set[str] = set()
    candidates: dict[str, list[str]] = defaultdict(list)
    for path, content in contents.items():
        filename = posixpath.basename(path)
        if filename in MANIFESTS or filename.endswith(".csproj"):
            root = _root(path)
            manifest = filename
            candidates[root].append(path)
            language = _language([p for p in paths if _root(p) == root or p.startswith(f"{root}/")], manifest)
            if language: languages.add(language)
            framework = _framework(manifest, _deps(manifest, content), content)
            if framework: frameworks.add(framework)
            tool = _build_tool(manifest)
            if tool: tools.add(tool)
    if not languages:
        for path in paths:
            language = LANGUAGE_BY_FILE.get(posixpath.splitext(path)[1].lower())
            if language: languages.add(language)
    if any(path.endswith("yarn.lock") for path in paths): tools.add("yarn")
    if any(path.endswith("pnpm-lock.yaml") for path in paths): tools.add("pnpm")
    dockerfiles = [path for path in paths if posixpath.basename(path).lower() == "dockerfile"]
    compose = [path for path in paths if posixpath.basename(path).lower() in {"docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml"}]
    actions = [path for path in paths if path.startswith(".github/workflows/") and path.endswith((".yml", ".yaml"))]
    kubernetes = [path for path in paths if ("k8s" in path.lower() or "kubernetes" in path.lower()) and path.endswith((".yml", ".yaml"))]
    helm = [path for path in paths if posixpath.basename(path) == "Chart.yaml"]
    terraform = [path for path in paths if path.endswith(".tf")]
    services = []
    for root, manifest_paths in sorted(candidates.items()):
        primary = posixpath.basename(manifest_paths[0])
        content = contents[manifest_paths[0]]
        service_paths = [p for p in paths if (p.startswith(f"{root}/") if root else True)]
        lang = _language(service_paths, primary)
        deps = _deps(primary, content)
        framework = _framework(primary, deps, content)
        dockerfile = next((p for p in dockerfiles if _root(p) == root or p == f"{root}/Dockerfile"), None)
        entry = next((p for p in service_paths if posixpath.basename(p) in {"main.py", "app.py", "manage.py", "main.go", "Main.java", "Application.java", "server.js", "index.js", "src/main.ts"}), None)
        port_match = re.search(r"(?i)(?:port|server\.port|EXPOSE)\s*[:= ]\s*(\d{2,5})", "\n".join(contents.get(p, "") for p in manifest_paths + ([dockerfile] if dockerfile else [])))
        services.append({"service_name": posixpath.basename(root) if root else repository.name, "service_path": root or ".", "language": lang, "framework": framework, "build_tool": _build_tool(primary), "dockerfile_path": dockerfile, "entry_point": entry, "port": int(port_match.group(1)) if port_match else None, "detection_confidence": round(min(0.99, 0.55 + (0.2 if framework else 0) + (0.15 if dockerfile else 0) + (0.1 if entry else 0)), 2), "detection_evidence": {"manifest_files": manifest_paths, "framework_dependencies": sorted(deps), "entry_point": entry, "dockerfile": dockerfile}})
    return {"branch": branch, "tree_truncated": bool(tree_data.get("truncated")), "inspected_files": sorted(contents), "detected_languages": sorted(languages), "detected_frameworks": sorted(frameworks), "build_tools": sorted(tools), "has_dockerfile": bool(dockerfiles), "has_docker_compose": bool(compose), "has_github_actions": bool(actions), "has_kubernetes": bool(kubernetes or helm), "has_helm": bool(helm), "has_terraform": bool(terraform), "project_structure": structure, "services": services, "evidence": {"dockerfiles": dockerfiles, "compose_files": compose, "github_actions": actions, "kubernetes_manifests": kubernetes, "helm_charts": helm, "terraform_files": terraform}}
