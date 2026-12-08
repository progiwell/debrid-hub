"""Validation tests for the multi-arch Docker publishing workflow."""

from pathlib import Path

import yaml

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKER_PUBLISH_WORKFLOW = REPO_ROOT / ".github" / "workflows" / "docker-publish.yml"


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
