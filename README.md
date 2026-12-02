# OCI Capacity Retry

Retry Oracle Cloud Infrastructure Resource Manager deployments when a compute shape is out of host capacity. Run it locally or use GitHub Actions with an optional Cloudflare Worker for scheduling.

The script submits an auto-approved Terraform Apply against an existing OCI stack. It monitors an Apply that's already running and skips provisioning if the stack already has a successful Apply. It waits **30 minutes** after a capacity failure and **60 minutes** after an OCI HTTP 429. The local retry loop is capped at 24 attempts and polls job status every 60 seconds.

## Prepare your OCI stack

1. Create or open a Resource Manager stack in the OCI region where you want to provision. Review a Terraform Plan and confirm the compute shape, networking, and any resources that could incur charges. Copy the **stack OCID** from the stack details. [Create a Resource Manager stack](https://docs.oracle.com/en-us/iaas/Content/ResourceManager/Tasks/create-stack.htm)
2. Generate an OCI API signing key or use an existing one. Save the private PEM securely and register the corresponding public key on your OCI user. Keep the user OCID, tenancy OCID, key fingerprint, and stack region handy. [OCI API signing keys](https://docs.oracle.com/en-us/iaas/Content/API/Concepts/apisigningkey.htm)
3. Confirm that the OCI user can read the stack and job logs and create Apply jobs. The stack also needs permission to manage the resources defined in its Terraform configuration. [Resource Manager IAM guidance](https://docs.oracle.com/en-us/iaas/Content/Security/Reference/resourcemanager_security.htm)

## Run locally

Clone the repository and install the Python dependencies in a virtual environment. The GitHub workflow uses Python 3.12.

```bash
git clone https://github.com/ShaptakNaskar/oracle-retry.git
cd oracle-retry
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
```

On Windows, use `py -3.12 -m venv .venv` and replace `.venv/bin/python` in the commands with `.\.venv\Scripts\python.exe`.

Configure the `[DEFAULT]` profile in `~/.oci/config` (`%USERPROFILE%\.oci\config` on Windows). Set `region` to the stack's region and `key_file` to the private PEM path. Put the stack OCID on one line in the ignored `.oci-stack-id` file at the repository root, or set the `OCI_STACK_ID` environment variable. [OCI configuration file](https://docs.oracle.com/en-us/iaas/Content/API/Concepts/sdkconfig.htm)

Verify access before starting the retry loop.

```bash
.venv/bin/python -u oracle_retry.py --check
.venv/bin/python -u oracle_retry.py
```

Use `--once` to handle a single Apply cycle. You can also supply credentials locally using the full set of OCI environment variables in the table below.

## Run with GitHub Actions

1. Fork this repository and enable workflows in the fork's **Actions** tab if prompted.
2. In your repository, open **Settings → Secrets and variables → Actions → New repository secret**. Add the following values. Keep your PEM and secret values out of commits. [GitHub Actions secrets](https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets)

   | Secret | Value |
   | --- | --- |
   | `OCI_USER` | OCI user OCID |
   | `OCI_TENANCY` | OCI tenancy OCID |
   | `OCI_FINGERPRINT` | Fingerprint of the registered API signing key |
   | `OCI_REGION` | Region of the stack, such as `ap-mumbai-1` |
   | `OCI_PRIVATE_KEY` | Full private PEM, including its header, footer, and line breaks |
   | `OCI_STACK_ID` | Resource Manager stack OCID |
   | `OCI_PRIVATE_KEY_PASSPHRASE` | Passphrase for an encrypted PEM, if applicable |

3. Open **Actions → Oracle capacity retry → Run workflow** on the default branch. Leave **Verify read-only OCI access** checked for the first run. When the check passes, clear it to submit or monitor an Apply. Each GitHub run handles one cycle. [Run a workflow manually](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)

## Schedule runs with Cloudflare Workers

Set up and verify GitHub Actions before deploying the Worker. The Worker checks every 15 minutes and dispatches a provisioning run when the workflow is idle. Run one retry loop per stack to avoid competing requests.

1. Create a fine-grained GitHub token for **your fork only** with **Actions → Read and write**. This allows the Worker to check and dispatch runs. [Create a token](https://github.com/settings/personal-access-tokens/new) · [GitHub dispatch permissions](https://docs.github.com/en/rest/actions/workflows#create-a-workflow-dispatch-event)
2. Save it as `GH_DISPATCH_TOKEN` in your Cloudflare **Secrets Store** with the **Workers** scope. Copy the store ID from Cloudflare. [Cloudflare Secrets Store setup](https://developers.cloudflare.com/secrets-store/integrations/workers/)
3. Copy [`cloudflare-worker/wrangler.example.jsonc`](cloudflare-worker/wrangler.example.jsonc) to `cloudflare-worker/wrangler.jsonc`. In that ignored file, set `GITHUB_REPOSITORY` to your `OWNER/REPO`, set `GITHUB_BRANCH` to your default branch, and replace `YOUR_SECRETS_STORE_ID` with your store ID. Use a Worker `name` available in your account.
4. From the repository root, deploy with Wrangler.

   ```bash
   npx wrangler login
   npx wrangler deploy --config cloudflare-worker/wrangler.jsonc
   ```

5. In Cloudflare, open **Workers & Pages → your Worker → Settings → Trigger Events**. The cron `*/15 * * * *` runs at minutes `00`, `15`, `30`, and `45` UTC. The Worker's logs show the dispatch, and GitHub shows it as `workflow_dispatch`. New cron settings can take up to 15 minutes to propagate. [Cloudflare Cron Triggers](https://developers.cloudflare.com/workers/configuration/cron-triggers/)

The 15-minute schedule controls when the Worker checks. The 30-minute OCI retry delay and 60-minute rate-limit cooldown still apply. When you're done, remove the Cron Trigger in Cloudflare or set `triggers.crons` to `[]` and redeploy.

## Troubleshooting

| What you see | What to check |
| --- | --- |
| `No host capacity available` | OCI couldn't allocate the compute shape. The Apply result is in the OCI Console under the stack's **Jobs**. A green Actions run can still report a capacity failure. |
| `Rate limited by Oracle` | An OCI HTTP 429 starts the 60-minute cooldown. Check for another retry loop using the same stack or OCI user. |
| OCI access check fails | Confirm the tenancy and user OCIDs, PEM and fingerprint, stack OCID, region, and IAM permissions. |
| `Previous automated Apply needs attention` | Review the failed or canceled job in the OCI Console. After correcting the issue, submit an Apply from the console to verify the fix. |
| Cloudflare tick shows a GitHub API error | Check the token expiry, fork selection, Actions permission, and Worker repository and branch settings. |
| `Successful Apply already exists` | The script found a successful Apply in the stack's job history. Turn off the schedule once the intended resources are ready. |
