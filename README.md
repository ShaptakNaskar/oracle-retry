# Oracle capacity retry

Retry an OCI Resource Manager Apply when the selected compute shape is out of host capacity. The stack supplies the Terraform configuration and uses an auto-approved Apply.

## GitHub Actions

The **Oracle capacity retry** workflow is scheduled for minutes 19 and 49 of each hour (UTC). GitHub may delay or skip scheduled runs. Each run handles one Apply, resumes an active Apply if one exists, and skips provisioning if the stack already has a successful Apply. The workflow serializes runs and waits at least 30 minutes after a capacity failure before creating another job. An HTTP 429 holds the workflow for 60 minutes before another run can proceed. For other deployment failures, check the job in the OCI Console.

Set `OCI_USER`, `OCI_TENANCY`, `OCI_FINGERPRINT`, `OCI_REGION`, `OCI_PRIVATE_KEY`, and `OCI_STACK_ID` as repository Actions secrets. Use the full PEM text for `OCI_PRIVATE_KEY`. Set `OCI_PRIVATE_KEY_PASSPHRASE` if the key is encrypted. The corresponding OCI user needs access to the stack and its jobs.

Use **Run workflow** with **Verify read-only OCI access** selected to check configuration without starting an Apply. Clear the checkbox to start a provisioning cycle manually. Stop your local retry loop when switching to Actions so both clients do not submit jobs for the same stack.

## Local use

Install the dependencies with `python -m pip install -r requirements.txt`. Configure the OCI SDK's default profile and either set `OCI_STACK_ID` or save the stack ID on a single line in the ignored `.oci-stack-id` file. The same OCI environment settings used by Actions can also supply local credentials.

Run `python -u oracle_retry.py` to retry up to 24 times, polling every 60 seconds and waiting 30 minutes between capacity failures. If Oracle returns HTTP 429, the script waits 60 minutes before continuing. Use `python -u oracle_retry.py --check` to verify stack and job access.
