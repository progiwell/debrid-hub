"""Validation tests for the multi-arch Docker publishing workflow."""

import re
from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKER_PUBLISH_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "docker-publish.yml"
DOCKERHUB_README = REPO_ROOT / "server" / "DOCKERHUB.md"


def _load_workflow() -> dict:
    return yaml.safe_load(DOCKER_PUBLISH_WORKFLOW.read_text(encoding="utf-8"))


def test_docker_publish_workflow_targets_ghcr_and_dockerhub() -> None:
    """Verify multi-arch publishing includes GHCR and conditional Docker Hub mirror."""
    workflow = _load_workflow()
    assert workflow["env"]["REGISTRY"] == "ghcr.io"
    assert workflow["env"]["IMAGE_NAME"] == "${{ github.repository }}"

    job = workflow["jobs"]["build-and-push"]
    steps = {step.get("name"): step for step in job["steps"]}

    cred_step = steps["Check Docker Hub credentials"]
    assert cred_step["id"] == "dockerhub"
    assert cred_step["env"]["DOCKERHUB_USERNAME"] == "${{ secrets.DOCKERHUB_USERNAME }}"
    assert cred_step["env"]["DOCKERHUB_TOKEN"] == "${{ secrets.DOCKERHUB_TOKEN }}"

    hub_login = steps["Log in to Docker Hub"]
    assert "steps.dockerhub.outputs.enabled == 'true'" in hub_login["if"]
    assert hub_login["with"]["username"] == "${{ secrets.DOCKERHUB_USERNAME }}"
    assert hub_login["with"]["password"] == "${{ secrets.DOCKERHUB_TOKEN }}"

    meta_images = steps["Extract Docker metadata"]["with"]["images"]
    assert "${{ env.REGISTRY }}/${{ env.IMAGE_NAME }}" in meta_images
    expected_mirror = (
        "name=docker.io/${{ env.IMAGE_NAME }},"
        "enable=${{ steps.dockerhub.outputs.enabled == 'true' }}"
    )
    assert expected_mirror in meta_images

    build_step = steps["Build and push Docker image"]
    assert build_step["with"]["platforms"] == "linux/amd64,linux/arm64"


def test_dockerhub_description_sync_step_uses_native_curl_and_masks_token() -> None:
    """Verify native curl/jq Docker Hub metadata sync guards, limits, and secret handling."""
    workflow = _load_workflow()
    steps = {step.get("name"): step for step in workflow["jobs"]["build-and-push"]["steps"]}

    sync_step = steps["Sync Docker Hub description"]
    condition = sync_step["if"]
    assert "github.event_name != 'pull_request'" in condition
    assert "steps.dockerhub.outputs.enabled == 'true'" in condition

    step_env = sync_step["env"]
    assert step_env["DOCKERHUB_USERNAME"] == "${{ secrets.DOCKERHUB_USERNAME }}"
    assert step_env["DOCKERHUB_TOKEN"] == "${{ secrets.DOCKERHUB_TOKEN }}"
    short_description = step_env["SHORT_DESCRIPTION"]
    assert 0 < len(short_description.encode("utf-8")) <= 100

    run_script = sync_step["run"]
    assert "${{ secrets." not in run_script
    assert "https://hub.docker.com/v2/auth/token" in run_script
    assert "https://hub.docker.com/v2/repositories/" in run_script
    assert "::add-mask::" in run_script
    assert "server/DOCKERHUB.md" in run_script


def test_dockerhub_overview_markdown_is_valid_and_opsec_clean() -> None:
    """Verify server/DOCKERHUB.md stays under Docker Hub limits and uses absolute links."""
    content = DOCKERHUB_README.read_text(encoding="utf-8")
    raw_bytes = content.encode("utf-8")
    assert 0 < len(raw_bytes) <= 25000

    assert "progiwell/debrid-hub:latest" in content
    assert "https://progiwell.com/tools/debrid-hub/" in content
    assert "GPL-3.0" in content
    cws_url = "https://chromewebstore.google.com/detail/debrid-hub/inoccpgkalhllpbglbbjdkdbffmgohhb"
    amo_url = "https://addons.mozilla.org/en-US/firefox/addon/debrid-hub/"
    assert cws_url in content
    assert amo_url in content

    readme_content = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    assert cws_url in readme_content
    assert amo_url in readme_content

    relative_links = re.findall(r"\]\((?!https?://|#)", content)
    assert relative_links == []

    lowered = content.lower()
    for forbidden in ("ahlun4211", "castiwell", "tailnet", "ts.net", "/users/"):
        assert forbidden not in lowered
