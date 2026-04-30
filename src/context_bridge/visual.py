"""Visual and ARIA snapshots through existing component explorers.

Context Bridge deliberately does not implement a component renderer. It adapts
existing Storybook, Ladle, or Histoire projects and uses Playwright to capture
the rendered story. Projects without stories get a precise unavailable note
instead of a fake screenshot.
"""

from __future__ import annotations

import base64
import json
import re
import subprocess
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable
from urllib.error import URLError
from urllib.request import urlopen


FRONTEND_COMPONENT_EXTENSIONS = {".tsx", ".jsx", ".vue", ".svelte"}
STORY_EXTENSIONS = {
    ".stories.tsx",
    ".stories.jsx",
    ".stories.ts",
    ".stories.js",
    ".story.tsx",
    ".story.jsx",
    ".story.ts",
    ".story.js",
}


@dataclass(frozen=True)
class ComponentSnapshot:
    path: str
    markdown: str
    ok: bool
    message: str = ""


@dataclass(frozen=True)
class VisualConfig:
    explorer: str
    command: tuple[str, ...]
    url: str
    timeout_seconds: int = 45
    story_url_template: str = ""


@dataclass(frozen=True)
class StoryTarget:
    story_path: Path
    url: str


def project_supports_frontend(root: Path) -> bool:
    package_json = root / "package.json"
    if not package_json.exists():
        return False
    try:
        data = json.loads(package_json.read_text(encoding="utf-8"))
    except Exception:
        return False
    deps = {**data.get("dependencies", {}), **data.get("devDependencies", {})}
    return any(name in deps for name in ("react", "vue", "svelte", "lit", "@storybook/react", "@ladle/react", "histoire"))


def is_component_path(path: str | Path) -> bool:
    return Path(path).suffix.lower() in FRONTEND_COMPONENT_EXTENSIONS


def render_component_snapshot(root: Path, rel_path: str, *, timeout_seconds: int = 45) -> ComponentSnapshot:
    target = root / rel_path
    if not target.exists():
        return ComponentSnapshot(rel_path, unavailable_markdown(rel_path, "component file does not exist"), False)
    if not project_supports_frontend(root):
        return ComponentSnapshot(rel_path, unavailable_markdown(rel_path, "frontend dependencies not detected"), False)

    config = load_visual_config(root, timeout_seconds=timeout_seconds)
    if config is None:
        reason = (
            "no component explorer configured. Add [visual] to .context-bridge.toml, "
            "or install Storybook, Ladle, or Histoire scripts in package.json"
        )
        return ComponentSnapshot(rel_path, unavailable_markdown(rel_path, reason), False)

    story = find_story_target(root, rel_path, config)
    if story is None:
        reason = "no colocated or sibling story file found for this component"
        return ComponentSnapshot(rel_path, unavailable_markdown(rel_path, reason), False)

    proc: subprocess.Popen[str] | None = None
    try:
        proc = subprocess.Popen(
            list(config.command),
            cwd=root,
            text=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
        )
        wait_for_http(config.url, timeout_seconds=config.timeout_seconds)
        png, aria = capture_with_playwright(story.url, timeout_seconds=config.timeout_seconds)
        return ComponentSnapshot(rel_path, render_snapshot_markdown(rel_path, png, aria, config.explorer, story.url), True)
    except Exception as exc:
        return ComponentSnapshot(rel_path, unavailable_markdown(rel_path, str(exc)), False)
    finally:
        if proc is not None:
            terminate_process(proc)


def load_visual_config(root: Path, *, timeout_seconds: int) -> VisualConfig | None:
    package_data = read_package_json(root)
    scripts = package_data.get("scripts", {}) if isinstance(package_data, dict) else {}
    deps = dependency_names(package_data)

    explicit = read_context_bridge_visual(root)
    if explicit:
        return explicit

    if "storybook" in scripts:
        return VisualConfig("storybook", ("npm", "run", "storybook", "--", "--ci", "--port", "6006"), "http://127.0.0.1:6006", timeout_seconds)
    if "ladle" in scripts:
        return VisualConfig("ladle", ("npm", "run", "ladle", "--", "--host", "127.0.0.1", "--port", "61000"), "http://127.0.0.1:61000", timeout_seconds)
    if "histoire" in scripts:
        return VisualConfig("histoire", ("npm", "run", "histoire", "--", "--host", "127.0.0.1", "--port", "6007"), "http://127.0.0.1:6007", timeout_seconds)

    if "@storybook/react" in deps or "@storybook/vue3" in deps or "@storybook/svelte" in deps:
        return VisualConfig("storybook", ("npx", "storybook", "dev", "--ci", "--port", "6006"), "http://127.0.0.1:6006", timeout_seconds)
    if "@ladle/react" in deps:
        return VisualConfig("ladle", ("npx", "ladle", "serve", "--host", "127.0.0.1", "--port", "61000"), "http://127.0.0.1:61000", timeout_seconds)
    if "histoire" in deps:
        return VisualConfig("histoire", ("npx", "histoire", "dev", "--host", "127.0.0.1", "--port", "6007"), "http://127.0.0.1:6007", timeout_seconds)
    return None


def read_context_bridge_visual(root: Path) -> VisualConfig | None:
    from .config import load_config

    data = load_config(root)
    visual = data.get("visual", {})
    if not isinstance(visual, dict):
        return None
    command = visual.get("command")
    url = visual.get("url")
    explorer = str(visual.get("explorer", "custom"))
    if isinstance(command, list) and all(isinstance(item, str) for item in command) and isinstance(url, str):
        timeout = visual.get("timeout_seconds", 45)
        template = visual.get("story_url_template", "")
        return VisualConfig(
            explorer,
            tuple(command),
            url,
            int(timeout) if isinstance(timeout, int) else 45,
            str(template) if isinstance(template, str) else "",
        )
    return None


def find_story_target(root: Path, rel_path: str, config: VisualConfig) -> StoryTarget | None:
    component = root / rel_path
    candidates = story_candidates(component)
    for story_path in candidates:
        if story_path.exists():
            if config.explorer == "storybook":
                story_id = storybook_story_id(config, root, story_path, rel_path)
            else:
                story_id = infer_story_id(root, story_path, config.explorer)
            return StoryTarget(story_path=story_path, url=story_url(config, story_id))
    return None


def story_candidates(component: Path) -> Iterable[Path]:
    suffix = component.suffix
    stem = component.name[: -len(suffix)] if suffix else component.name
    for ext in STORY_EXTENSIONS:
        yield component.with_name(stem + ext)
    story_dir = component.parent / "__stories__"
    for ext in STORY_EXTENSIONS:
        yield story_dir / (stem + ext)


def infer_story_id(root: Path, story_path: Path, explorer: str) -> str:
    rel = story_path.relative_to(root).as_posix()
    without_story = re.sub(r"\.stories?\.[^.]+$", "", rel)
    slug = re.sub(r"[^A-Za-z0-9]+", "-", without_story).strip("-").lower()
    if explorer == "storybook":
        return f"{slug}--default"
    if explorer == "ladle":
        return f"{slug}-default"
    if explorer == "histoire":
        return slug
    return slug


def story_url(config: VisualConfig, story_id: str) -> str:
    base = config.url.rstrip("/")
    if config.story_url_template:
        return config.story_url_template.replace("{base}", base).replace("{story_id}", story_id)
    if config.explorer == "storybook":
        return f"{base}/iframe.html?id={story_id}"
    if config.explorer == "ladle":
        return f"{base}/?story={story_id}"
    if config.explorer == "histoire":
        return f"{base}/story/{story_id}"
    return base


def storybook_story_id(config: VisualConfig, root: Path, story_path: Path, component_rel_path: str) -> str:
    index = fetch_storybook_index(config.url)
    rel_story = story_path.relative_to(root).as_posix()
    wanted = {rel_story, f"./{rel_story}", component_rel_path, f"./{component_rel_path}"}
    entries = index.get("entries", index.get("stories", {}))
    if isinstance(entries, dict):
        for story_id, entry in entries.items():
            if not isinstance(entry, dict):
                continue
            paths = {
                str(entry.get("importPath", "")),
                str(entry.get("componentPath", "")),
                str(entry.get("rawComponentPath", "")),
            }
            normalized = {path.lstrip("./") for path in paths if path}
            if normalized.intersection(path.lstrip("./") for path in wanted):
                return str(entry.get("id") or story_id)
    return infer_story_id(root, story_path, "storybook")


def fetch_storybook_index(base_url: str) -> dict[str, object]:
    base = base_url.rstrip("/")
    for name in ("index.json", "stories.json"):
        try:
            with urlopen(f"{base}/{name}", timeout=5) as response:
                if 200 <= response.status < 300:
                    data = json.loads(response.read().decode("utf-8"))
                    if isinstance(data, dict):
                        return data
        except Exception:
            continue
    return {}


def capture_with_playwright(url: str, *, timeout_seconds: int) -> tuple[str, str]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("playwright is not installed; install context-bridge[visual] and run `playwright install chromium`") from exc

    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": 1280, "height": 900})
        page.goto(url, wait_until="networkidle", timeout=timeout_seconds * 1000)
        png_bytes = page.screenshot(type="png", full_page=False)
        aria = capture_aria(page)
        browser.close()
    return base64.b64encode(png_bytes).decode("ascii"), aria


def capture_aria(page) -> str:  # type: ignore[no-untyped-def]
    body = page.locator("body")
    if hasattr(body, "aria_snapshot"):
        try:
            try:
                return body.aria_snapshot(mode="ai") or "(empty)"
            except TypeError:
                return body.aria_snapshot() or "(empty)"
        except Exception:
            pass
    try:
        snapshot = page.accessibility.snapshot()
        return json.dumps(snapshot, ensure_ascii=False, indent=2)
    except Exception as exc:
        return f"- note: ARIA snapshot unavailable: {exc}"


def wait_for_http(url: str, *, timeout_seconds: int) -> None:
    deadline = time.time() + timeout_seconds
    last_error = ""
    while time.time() < deadline:
        try:
            with urlopen(url, timeout=2) as response:
                if 200 <= response.status < 500:
                    return
        except (OSError, URLError) as exc:
            last_error = str(exc)
        time.sleep(0.5)
    raise RuntimeError(f"component explorer did not become ready at {url}: {last_error}")


def render_snapshot_markdown(rel_path: str, png_b64: str, aria: str, explorer: str, url: str) -> str:
    image = f"![component](data:image/png;base64,{png_b64})" if png_b64 else "_No screenshot captured._"
    return (
        f"## {rel_path} - Visual Snapshot\n\n"
        f"- Explorer: `{explorer}`\n"
        f"- URL: `{url}`\n\n"
        f"{image}\n\n"
        "## ARIA Tree\n\n"
        "```yaml\n"
        f"{aria.rstrip()}\n"
        "```\n"
    )


def unavailable_markdown(rel_path: str, reason: str) -> str:
    return (
        f"## {rel_path} - Visual Snapshot\n\n"
        "_Snapshot unavailable._\n\n"
        "## ARIA Tree\n\n"
        "```yaml\n"
        f"- unavailable: {json.dumps(reason, ensure_ascii=False)}\n"
        "```\n"
    )


def read_package_json(root: Path) -> dict[str, object]:
    package_json = root / "package.json"
    if not package_json.exists():
        return {}
    try:
        data = json.loads(package_json.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def dependency_names(package_data: dict[str, object]) -> set[str]:
    deps: set[str] = set()
    for key in ("dependencies", "devDependencies", "peerDependencies"):
        value = package_data.get(key)
        if isinstance(value, dict):
            deps.update(str(name) for name in value)
    return deps


def terminate_process(proc: subprocess.Popen[str]) -> None:
    proc.terminate()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=5)
