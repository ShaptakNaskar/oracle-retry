const repositoryName = /^[a-zA-Z0-9-]+\/[a-zA-Z0-9_.-]+$/;

export default {
  async scheduled(_controller, env) {
    const repository = env.GITHUB_REPOSITORY?.trim();
    const branch = env.GITHUB_BRANCH?.trim();
    if (!repository || !repositoryName.test(repository) || !branch) {
      throw new Error("Set GITHUB_REPOSITORY to OWNER/REPO and GITHUB_BRANCH to the default branch.");
    }

    const workflowUrl = `https://api.github.com/repos/${repository}/actions/workflows/oracle-retry.yml`;
    const token = (await env.GH_DISPATCH_TOKEN.get())?.trim();
    if (!token) {
      throw new Error("The GitHub dispatch token is empty.");
    }

    const headers = {
      Accept: "application/vnd.github+json",
      Authorization: `Bearer ${token}`,
      "User-Agent": "oracle-retry-scheduler",
      "X-GitHub-Api-Version": "2026-03-10",
    };
    const runQuery = new URLSearchParams({ branch, per_page: "10" });
    const runs = await fetch(`${workflowUrl}/runs?${runQuery}`, { headers });
    if (!runs.ok) {
      throw new Error(`GitHub run lookup failed with HTTP ${runs.status}.`);
    }

    const { workflow_runs: recentRuns } = await runs.json();
    if (recentRuns.some((run) => run.status !== "completed")) {
      console.log("The GitHub workflow is already active. Skipping this tick.");
      return;
    }

    const dispatch = await fetch(`${workflowUrl}/dispatches`, {
      method: "POST",
      headers: { ...headers, "Content-Type": "application/json" },
      body: JSON.stringify({ ref: branch, inputs: { check_only: false } }),
    });
    if (!dispatch.ok) {
      throw new Error(`GitHub workflow dispatch failed with HTTP ${dispatch.status}.`);
    }

    const run = dispatch.status === 200 ? await dispatch.json() : null;
    if (Number.isSafeInteger(run?.workflow_run_id)) {
      console.log(`Dispatched GitHub workflow run ${run.workflow_run_id}.`);
    } else {
      console.log("GitHub accepted the workflow dispatch.");
    }
  },
};
