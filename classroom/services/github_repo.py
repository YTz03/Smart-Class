import io
import pathlib
import re
import zipfile
import httpx

from classroom.services.errors import GitHubRepoError, ValidationProblemError

GITHUB_REPO_RE = re.compile(
    r"^https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+?)(?:\.git|/.*)?$"
)
ALLOWED_EXTENSIONS = {
    ".py",
    ".js",
    ".ts",
    ".jsx",
    ".tsx",
    ".html",
    ".css",
    ".java",
    ".c",
    ".cpp",
    ".h",
    ".sql",
    ".md",
    ".yml",
    ".yaml",
    ".toml",
    ".json",
    ".txt",
}
ALLOWED_FILENAMES = {"dockerfile", "makefile", "readme"}
SKIP_DIR_PARTS = {
    ".git",
    "node_modules",
    "__pycache__",
    ".venv",
    "venv",
    "dist",
    "build",
    "staticfiles",
}


class GitHubRepoService:
    @classmethod
    def parse_owner_repo(cls, github_url: str) -> tuple[str, str]:
        cleaned = str(github_url or "").strip()
        m = GITHUB_REPO_RE.match(cleaned)
        if not m:
            raise ValidationProblemError(
                "Invalid GitHub repository URL. Expected format: https://github.com/<owner>/<repo>."
            )
        return m.group(1), m.group(2)

    @classmethod
    def fetch_public_repo_sources(
        cls, github_url: str, max_bytes: int = 150_000
    ) -> str:
        owner, repo = cls.parse_owner_repo(github_url)
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "SmartClass-RepoInspector/1.0",
        }
        try:
            with httpx.Client(
                timeout=20.0, follow_redirects=True, headers=headers
            ) as client:
                meta_resp = client.get(
                    f"https://api.github.com/repos/{owner}/{repo}"
                )
                if meta_resp.status_code == 404:
                    raise GitHubRepoError(
                        f"GitHub repository '{owner}/{repo}' was not found or is private.",
                        status=404,
                        error_code="GITHUB_REPO_NOT_FOUND",
                    )
                if meta_resp.status_code == 403:
                    raise GitHubRepoError(
                        "GitHub API rate limit or access restriction encountered.",
                        status=403,
                        error_code="GITHUB_FORBIDDEN",
                    )
                if meta_resp.status_code >= 400:
                    raise GitHubRepoError(
                        f"GitHub API returned HTTP {meta_resp.status_code}.",
                        status=meta_resp.status_code,
                    )
                default_branch = meta_resp.json().get("default_branch", "main")
                zip_resp = client.get(
                    f"https://api.github.com/repos/{owner}/{repo}/zipball/{default_branch}"
                )
                if zip_resp.status_code >= 400:
                    raise GitHubRepoError(
                        f"Could not download repository archive (HTTP {zip_resp.status_code}).",
                        status=zip_resp.status_code,
                    )
        except httpx.HTTPError as exc:
            raise GitHubRepoError(
                f"Network error contacting GitHub for '{owner}/{repo}': {exc}",
                status=503,
                error_code="GITHUB_NETWORK_ERROR",
            ) from exc

        collected_chunks: list[str] = []
        total_bytes = 0
        try:
            with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
                for info in sorted(zf.infolist(), key=lambda i: i.filename):
                    if info.is_dir():
                        continue
                    parts = pathlib.PurePosixPath(info.filename).parts
                    rel_parts = parts[1:] if len(parts) > 1 else parts
                    rel_path = "/".join(rel_parts)
                    if not rel_path or any(
                        p.lower() in SKIP_DIR_PARTS for p in rel_parts
                    ):
                        continue
                    ext = pathlib.PurePosixPath(rel_path).suffix.lower()
                    fname = pathlib.PurePosixPath(rel_path).name.lower()
                    if ext not in ALLOWED_EXTENSIONS and fname not in ALLOWED_FILENAMES:
                        continue
                    raw = zf.read(info.filename)
                    if b"\x00" in raw:
                        continue
                    remaining = max_bytes - total_bytes
                    if remaining <= 0:
                        break
                    sliced = raw[:remaining]
                    text = sliced.decode("utf-8", errors="replace")
                    total_bytes += len(sliced)
                    collected_chunks.append(f"=== FILE: {rel_path} ===\n{text}\n")
        except zipfile.BadZipFile as exc:
            raise GitHubRepoError(
                f"Downloaded archive for '{owner}/{repo}' is invalid.",
                status=422,
                error_code="INVALID_REPO_ARCHIVE",
            ) from exc

        if not collected_chunks:
            raise GitHubRepoError(
                f"No readable source files found in '{owner}/{repo}'.",
                status=422,
                error_code="EMPTY_REPO_SOURCES",
            )
        return "\n".join(collected_chunks)
