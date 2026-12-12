import fnmatch
import json
import posixpath
import re
import shutil
from pathlib import PurePosixPath
from typing import Any

from app.models.dockerfile import DockerfileConfiguration
from app.models.repository_analysis import RepositoryService

MAX_TREE_ENTRIES = 10000
MAX_FILE_BYTES = 100_000
DOCKERFILE_NAME = re.compile(r"^dockerfile(?:[._-][a-z0-9][a-z0-9._-]*)?$", re.IGNORECASE)


def is_dockerfile_path(path: str) -> bool:
    return bool(DOCKERFILE_NAME.fullmatch(posixpath.basename(path)))


def find_dockerfiles(tree: dict[str, Any]) -> list[dict[str, Any]]:
    entries = [item for item in tree.get("tree", []) if item.get("type") == "blob" and isinstance(item.get("path"), str)]
    return [item for item in entries if is_dockerfile_path(item["path"])][:MAX_TREE_ENTRIES]


def service_for_path(path: str, services: list[RepositoryService], repository_name: str) -> tuple[RepositoryService | None, str, str]:
    matching = [service for service in services if service.service_path == "." or path == service.service_path or path.startswith(service.service_path.rstrip("/") + "/")]
    service = max(matching, key=lambda item: len(item.service_path), default=None)
    if service:
        context = service.service_path or "."
        return service, service.service_name, context
    return None, repository_name, "."


def next_version(configurations: list[DockerfileConfiguration], path: str, branch: str) -> int:
    return max((item.version for item in configurations if item.dockerfile_path == path and item.branch_name == branch), default=0) + 1


def _json_file(files: dict[str, str], path: str) -> dict[str, Any]:
    try:
        value = json.loads(files.get(path, "{}"))
        return value if isinstance(value, dict) else {}
    except (json.JSONDecodeError, TypeError):
        return {}


def infer_runtime(language: str | None, files: dict[str, str], service_path: str) -> str | None:
    prefix = "" if service_path == "." else service_path.rstrip("/") + "/"
    if language and language.lower() == "python":
        for name in (".python-version", "runtime.txt"):
            match = re.search(r"(?:python-)?(3\.\d+)", files.get(prefix + name, ""))
            if match:
                return match.group(1)
        match = re.search(r"requires-python\s*=\s*[\"'](?:>=|~=|==)?\s*(3\.\d+)", files.get(prefix + "pyproject.toml", ""))
        return match.group(1) if match else "3.12"
    if language and language.lower() in {"javascript", "typescript", "node.js", "node"}:
        engine = (_json_file(files, prefix + "package.json").get("engines") or {}).get("node", "")
        match = re.search(r"(?:\^|~|>=|v)?(\d{2})", engine)
        if not match:
            match = re.search(r"\d{2}", files.get(prefix + ".nvmrc", files.get(prefix + ".node-version", "")))
        return match.group(1) if match else "22"
    if language and language.lower() == "go":
        match = re.search(r"(?m)^go\s+(\d+\.\d+)", files.get(prefix + "go.mod", ""))
        return match.group(1) if match else "1.24"
    return None


def _shell_words(command: str) -> list[str]:
    return re.findall(r"(?:[^\s\"']+|\"[^\"]*\"|'[^']*')+", command)


def generate_dockerfile(*, service_name: str, service_path: str, language: str | None, framework: str | None, files: dict[str, str], startup_command: str | None = None) -> tuple[str | None, str | None]:
    """Return a conservative template or an explanation when key details are unknown."""
    prefix = "" if service_path == "." else service_path.rstrip("/") + "/"
    runtime = infer_runtime(language, files, service_path)
    if language and language.lower() == "python":
        requirements, pyproject = files.get(prefix + "requirements.txt"), files.get(prefix + "pyproject.toml")
        if not requirements and not pyproject:
            return None, f"{service_name}: no supported Python dependency file was found."
        entry = next((name for name in ("main.py", "app.py") if prefix + name in files), None)
        if not startup_command and entry:
            source = files.get(prefix + entry, "")
            if re.search(r"\bFastAPI\s*\(", source):
                module = (prefix + entry)[:-3].replace("/", ".").strip(".")
                app_instance = re.search(r"\b([A-Za-z_]\w*)\s*=\s*FastAPI\s*\(", source)
                if not app_instance:
                    return None, f"{service_name}: confirm the FastAPI application variable and production startup command."
                startup_command = f"uvicorn {module}:{app_instance.group(1)} --host 0.0.0.0"
            elif re.search(r"\bFlask\s*\(", source):
                if not startup_command:
                    return None, f"{service_name}: confirm the production WSGI startup command for this Flask application."
            else:
                startup_command = f"python {entry}"
        if not startup_command:
            return None, f"{service_name}: confirm the application startup command."
        install = "COPY requirements.txt ./\nRUN pip install --no-cache-dir -r requirements.txt" if requirements else "COPY pyproject.toml ./\nRUN pip install --no-cache-dir ."
        if framework and framework.lower() == "fastapi" and "uvicorn" not in (requirements or pyproject or "").lower():
            install += " uvicorn" if requirements else "\nRUN pip install --no-cache-dir uvicorn"
        command = ", ".join(json.dumps(part) for part in _shell_words(startup_command))
        return f"FROM python:{runtime}-slim\n\nENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1\nWORKDIR /app\n\n{install}\nCOPY . .\n\nRUN useradd --create-home --shell /usr/sbin/nologin appuser\nUSER appuser\n\nCMD [{command}]\n", None
    if language and language.lower() in {"javascript", "typescript", "node.js", "node"}:
        package = _json_file(files, prefix + "package.json")
        if not package:
            return None, f"{service_name}: package.json is missing or invalid."
        scripts = package.get("scripts") or {}
        lock = next((name for name in ("package-lock.json", "npm-shrinkwrap.json", "yarn.lock", "pnpm-lock.yaml") if prefix + name in files), None)
        if lock in {"package-lock.json", "npm-shrinkwrap.json"}:
            install = "COPY package*.json ./\nRUN npm ci"
        elif lock == "yarn.lock":
            install = "COPY package.json yarn.lock ./\nRUN corepack enable && yarn install --frozen-lockfile"
        elif lock == "pnpm-lock.yaml":
            install = "COPY package.json pnpm-lock.yaml ./\nRUN corepack enable && pnpm install --frozen-lockfile"
        else:
            return None, f"{service_name}: no lockfile found; confirm the dependency installation command."
        if framework and framework.lower() in {"react", "vue", "angular"}:
            if "build" not in scripts:
                return None, f"{service_name}: no package build script was found."
            vite_config = files.get(prefix + "vite.config.ts", files.get(prefix + "vite.config.js", ""))
            out_match = re.search(r"outDir\s*:\s*['\"]([^'\"]+)", vite_config)
            out_dir = out_match.group(1) if out_match else "dist" if vite_config else "build"
            return f"FROM node:{runtime}-alpine AS build\nWORKDIR /app\n\n{install}\nCOPY . .\nRUN npm run build\n\nFROM nginx:alpine\nCOPY --from=build /app/{out_dir} /usr/share/nginx/html\n", None
        start = startup_command or ("npm start" if "start" in scripts else None)
        if not start:
            return None, f"{service_name}: confirm the production startup command."
        command = ", ".join(json.dumps(part) for part in _shell_words(start))
        return f"FROM node:{runtime}-alpine\nWORKDIR /app\n\n{install}\nCOPY . .\nENV NODE_ENV=production\nRUN addgroup -S app && adduser -S app -G app\nUSER app\n\nCMD [{command}]\n", None
    if language and language.lower() == "go":
        if prefix + "go.mod" not in files:
            return None, f"{service_name}: go.mod is missing."
        main_files = sorted(path for path in files if path.endswith("/main.go") or path == prefix + "main.go")
        if not main_files:
            return None, f"{service_name}: confirm the Go application entry point; no main.go file was found."
        entry_dir = posixpath.dirname(main_files[0])[len(prefix):].strip("/")
        target = f"./{entry_dir}" if entry_dir else "."
        return f"FROM golang:{runtime}-alpine AS build\nWORKDIR /src\nCOPY go.mod go.sum* ./\nRUN go mod download\nCOPY . .\nRUN CGO_ENABLED=0 go build -o /out/app {target}\n\nFROM scratch\nCOPY --from=build /out/app /app\nUSER 65532:65532\nENTRYPOINT [\"/app\"]\n", None
    if language and language.lower() == "java":
        if (framework or "").lower() != "spring boot":
            return None, f"{service_name}: confirm the Java build and runtime command; the automatic Java template supports detected Spring Boot applications."
        java_version = "21"
        java_config = files.get(prefix + "pom.xml", "") + files.get(prefix + "build.gradle", "") + files.get(prefix + "build.gradle.kts", "")
        java_match = re.search(r"(?:<java\.version>|sourceCompatibility\s*=\s*['\"]?)(\d{2})", java_config)
        if java_match:
            java_version = java_match.group(1)
        if prefix + "pom.xml" in files:
            wrapper = "COPY mvnw ./\nCOPY .mvn .mvn\nRUN chmod +x mvnw && ./mvnw -B -DskipTests package" if prefix + "mvnw" in files else "RUN mvn -B -DskipTests package"
            copy_manifest = "COPY pom.xml ./\nCOPY src ./src\n"
            builder = f"FROM maven:3-eclipse-temurin-{java_version} AS build\nWORKDIR /workspace\n{copy_manifest}{wrapper}\nRUN for jar in target/*.jar; do case \"$jar\" in *.original) continue;; esac; cp \"$jar\" /app.jar; break; done\n"
        elif prefix + "build.gradle" in files or prefix + "build.gradle.kts" in files:
            if prefix + "gradlew" not in files:
                return None, f"{service_name}: Gradle wrapper was not found; confirm the build tool setup."
            builder = f"FROM eclipse-temurin:{java_version}-jdk AS build\nWORKDIR /workspace\nCOPY . .\nRUN chmod +x gradlew && ./gradlew bootJar --no-daemon\nRUN for jar in build/libs/*.jar; do case \"$jar\" in *-plain.jar) continue;; esac; cp \"$jar\" /app.jar; break; done\n"
        else:
            return None, f"{service_name}: Maven or Gradle build files were not found."
        return builder + f"\nFROM eclipse-temurin:{java_version}-jre\nWORKDIR /app\nCOPY --from=build /app.jar ./app.jar\nUSER 10001:10001\nENTRYPOINT [\"java\", \"-jar\", \"app.jar\"]\n", None
    return None, f"{service_name}: no verified Dockerfile template is available for {language or 'the detected language'} yet."


DOCKER_INSTRUCTIONS = {"ADD", "ARG", "CMD", "COPY", "ENTRYPOINT", "ENV", "EXPOSE", "FROM", "HEALTHCHECK", "LABEL", "MAINTAINER", "ONBUILD", "RUN", "SHELL", "STOPSIGNAL", "USER", "VOLUME", "WORKDIR"}


def validate_dockerfile(content: str, tree_paths: set[str], build_context_path: str = ".") -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    docker_cli_available = shutil.which("docker") is not None
    info = ["Static checks completed. Base image registry availability was not queried."]
    if docker_cli_available:
        info.append("Docker CLI is installed. Static validation does not run a Docker build; use the Builds page to start one.")
    else:
        info.append("Static validation completed without Docker. Use the Builds page to start an actual Docker build when the daemon is available.")
    info.append("Repository code is never executed by static validation.")
    instructions: list[tuple[int, str, str]] = []
    logical_lines: list[tuple[int, str]] = []
    buffer = ""
    buffer_start = 1
    for number, line in enumerate(content.splitlines(), 1):
        stripped = line.strip()
        if not buffer:
            buffer_start = number
        continued = stripped.endswith("\\")
        buffer += (stripped[:-1] + " " if continued else stripped)
        if not continued:
            logical_lines.append((buffer_start, buffer))
            buffer = ""
    if buffer:
        logical_lines.append((buffer_start, buffer))
    for number, stripped in logical_lines:
        if not stripped or stripped.startswith("#"):
            continue
        match = re.match(r"([A-Za-z]+)(?:\s+|$)(.*)", stripped)
        if not match:
            errors.append(f"Line {number}: invalid instruction syntax.")
            continue
        name, argument = match.group(1).upper(), match.group(2).strip()
        if name not in DOCKER_INSTRUCTIONS:
            errors.append(f"Line {number}: unknown Dockerfile instruction {name}.")
            continue
        if name in {"FROM", "COPY", "ADD", "RUN", "CMD", "ENTRYPOINT", "WORKDIR", "USER"} and not argument:
            errors.append(f"Line {number}: {name} requires an argument.")
        instructions.append((number, name, argument))
    if not any(name == "FROM" for _, name, _ in instructions):
        errors.append("A Dockerfile must contain a FROM instruction.")
    for number, name, argument in instructions:
        if name == "FROM" and not [part for part in argument.split() if not part.startswith("--") and part.upper() != "AS"]:
            errors.append(f"Line {number}: FROM must specify a base image.")
    if not any(name in {"CMD", "ENTRYPOINT"} for _, name, _ in instructions):
        warnings.append("No CMD or ENTRYPOINT was found; the image may not start an application by default.")
    if not any(name == "USER" for _, name, _ in instructions):
        warnings.append("No USER instruction was found; the container may run as root.")
    if re.search(r"(?im)^\s*FROM\s+[^\s]+:latest(?:\s|$)", content):
        warnings.append("A mutable :latest base image tag is used.")
    if re.search(r"(?i)(?:password|secret|token|api[_-]?key)\s*=\s*\S+", content):
        warnings.append("A possible hardcoded credential appears in the Dockerfile; use a build secret or runtime secret instead.")
    if re.search(r"(?i)curl\s+[^\n|]+\|\s*(?:sh|bash)", content):
        warnings.append("A remote script is piped directly to a shell.")
    for number, instruction, argument in instructions:
        if instruction == "RUN":
            package_path = "package.json" if build_context_path == "." else posixpath.join(build_context_path, "package.json")
            if re.search(r"\bnpm\s+(?:ci|install)\b", argument) and package_path not in tree_paths:
                errors.append(f"Line {number}: npm dependency installation requires package.json in the build context.")
            requirements = re.search(r"pip\s+install[^\n]*?-r\s+([^\s]+)", argument)
            if requirements:
                requirement_path = posixpath.normpath(posixpath.join("" if build_context_path == "." else build_context_path, requirements.group(1)))
                if requirement_path not in tree_paths:
                    errors.append(f"Line {number}: dependency file '{requirements.group(1)}' was not found in the repository build context.")
        if instruction == "ADD":
            warnings.append(f"Line {number}: prefer COPY unless ADD archive or URL handling is needed.")
        if instruction not in {"COPY", "ADD"}:
            continue
        source_text = re.sub(r"^(?:--[^ ]+\s+)+", "", argument)
        try:
            parts = json.loads(source_text) if source_text.startswith("[") else source_text.split()
        except json.JSONDecodeError:
            errors.append(f"Line {number}: COPY/ADD JSON form is invalid.")
            continue
        for source in (parts[:-1] if len(parts) >= 2 else []):
            if source.startswith("--from=") or source.startswith(("http://", "https://")):
                continue
            if source.startswith("/") or "$" in source:
                continue
            candidate = posixpath.normpath(posixpath.join("" if build_context_path == "." else build_context_path, source))
            if not any(fnmatch.fnmatch(path, candidate) for path in tree_paths) and not (source in {".", "./"} and candidate in {".", build_context_path}):
                errors.append(f"Line {number}: COPY/ADD source '{source}' was not found in the repository build context.")
    result_status = "FAILED" if errors else "WARNING" if warnings else "PASSED"
    return {"status": result_status, "errors": list(dict.fromkeys(errors)), "warnings": list(dict.fromkeys(warnings)), "info": info, "build_performed": False, "docker_cli_available": docker_cli_available}
