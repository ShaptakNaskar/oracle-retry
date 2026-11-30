import argparse
import math
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import oci

RETRY_INTERVAL = 1800
POLL_INTERVAL = 60
MAX_ATTEMPTS = 24
THROTTLE_COOLDOWN = 3600
ACTIVE = {"ACCEPTED", "IN_PROGRESS", "CANCELING"}
JOB_PREFIX = "Auto-retry-"
OCI_ENV = {
    "user": "OCI_USER",
    "tenancy": "OCI_TENANCY",
    "fingerprint": "OCI_FINGERPRINT",
    "region": "OCI_REGION",
    "key_content": "OCI_PRIVATE_KEY",
}
models = oci.resource_manager.models


class ConfigurationError(Exception):
    pass


class UnexpectedApplyError(Exception):
    pass


def load_settings():
    stack_id = os.environ.get("OCI_STACK_ID", "").strip()
    if not stack_id:
        stack_file = Path(__file__).with_name(".oci-stack-id")
        if stack_file.is_file():
            stack_id = stack_file.read_text().strip()
    if not stack_id:
        raise ConfigurationError("Set OCI_STACK_ID or create .oci-stack-id.")

    config = {key: os.environ.get(name) for key, name in OCI_ENV.items()}
    if any(config.values()) or os.environ.get("GITHUB_ACTIONS") == "true":
        missing = [name for key, name in OCI_ENV.items() if not config[key]]
        if missing:
            raise ConfigurationError(f"Missing OCI settings: {', '.join(missing)}")
        if passphrase := os.environ.get("OCI_PRIVATE_KEY_PASSPHRASE"):
            config["pass_phrase"] = passphrase
    else:
        config = oci.config.from_file()

    return config, stack_id


def log(message):
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    print(f"[{stamp}] {message}", flush=True)


def monitor(client, job_id):
    previous = None
    while True:
        state = client.get_job(job_id).data.lifecycle_state
        if state != previous:
            log(f"Job status: {state}")
            previous = state
        if state not in ACTIVE:
            return state
        time.sleep(POLL_INTERVAL)


def stack_jobs(client, stack_id):
    page = None
    while True:
        response = client.list_jobs(
            stack_id=stack_id,
            sort_by="TIMECREATED",
            sort_order="DESC",
            limit=100,
            page=page,
        )
        yield from response.data
        page = response.next_page
        if not page:
            return


def is_capacity_failure(client, job_id):
    logs = client.get_job_logs_content(job_id).data.lower()
    return "out of host capacity" in logs or "out of capacity for shape" in logs


def find_or_create_apply(client, stack_id, attempt, once):
    while True:
        active = None
        latest_apply = None
        for job in stack_jobs(client, stack_id):
            if job.operation == "APPLY":
                if job.lifecycle_state == "SUCCEEDED":
                    log("Successful Apply already exists. Stopping.")
                    return None
                if latest_apply is None:
                    latest_apply = job
            if active is None and job.lifecycle_state in ACTIVE:
                active = job

        if active:
            if active.operation != "APPLY":
                log("Another stack operation is active. Stopping.")
                return None
            log("Monitoring existing Apply job.")
            return active

        # Scheduled runs can start sooner than the previous job's retry interval.
        if once and latest_apply and (latest_apply.display_name or "").startswith(JOB_PREFIX):
            if latest_apply.lifecycle_state != "FAILED" or not is_capacity_failure(
                client, latest_apply.id
            ):
                raise UnexpectedApplyError
            if latest_apply.time_finished:
                elapsed = (datetime.now(timezone.utc) - latest_apply.time_finished).total_seconds()
                delay = math.ceil(RETRY_INTERVAL - elapsed)
                if delay > 0:
                    log(f"Waiting {delay} seconds before the next Apply.")
                    time.sleep(delay)
                    continue
        break

    log(f"Provisioning attempt #{attempt}")
    return client.create_job(
        models.CreateJobDetails(
            stack_id=stack_id,
            display_name=f"{JOB_PREFIX}{int(time.time())}",
            job_operation_details=models.CreateApplyJobOperationDetails(
                execution_plan_strategy="AUTO_APPROVED"
            ),
        ),
        retry_strategy=oci.retry.NoneRetryStrategy(),
    ).data


def main(client, stack_id, once):
    max_attempts = 1 if once else MAX_ATTEMPTS
    for attempt in range(1, max_attempts + 1):
        try:
            job = find_or_create_apply(client, stack_id, attempt, once)
            if job is None:
                return 0

            state = monitor(client, job.id)
            if state == "SUCCEEDED":
                log("Success. Your Oracle instance is ready.")
                return 0
            if state != "FAILED" or not is_capacity_failure(client, job.id):
                log("Apply stopped unexpectedly. Check the job in the OCI Console.")
                return 1
        except oci.exceptions.ServiceError as error:
            if error.status != 429:
                raise
            log(f"Rate limited by Oracle. Cooling down for {THROTTLE_COOLDOWN // 60} minutes.")
            time.sleep(THROTTLE_COOLDOWN)
            continue

        log("No host capacity available.")
        if attempt < max_attempts:
            log(f"Retrying in {RETRY_INTERVAL // 60} minutes...")
            time.sleep(RETRY_INTERVAL)

    if not once:
        log("Maximum retry attempts reached.")
    return 0


def run():
    parser = argparse.ArgumentParser(description="Retry an OCI Resource Manager Apply.")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--once", action="store_true", help="Run one provisioning cycle.")
    modes.add_argument("--check", action="store_true", help="Verify read-only OCI access.")
    args = parser.parse_args()

    try:
        config, stack_id = load_settings()
        client = oci.resource_manager.ResourceManagerClient(config)
        if args.check:
            client.get_stack(stack_id)
            client.list_jobs(stack_id=stack_id, limit=1)
            log("Verified read-only OCI stack and job access.")
            return 0
        return main(client, stack_id, args.once)
    except KeyboardInterrupt:
        log("Stopped by user.")
        return 130
    except ConfigurationError as error:
        log(str(error))
    except oci.exceptions.ServiceError as error:
        log(f"OCI request failed with HTTP {error.status}. Check the OCI Console.")
    except UnexpectedApplyError:
        log("Previous automated Apply needs attention. Check the job in the OCI Console.")
    except Exception as error:
        log(f"Run failed ({type(error).__name__}). Check local OCI configuration and the OCI Console.")
    return 1


if __name__ == "__main__":
    raise SystemExit(run())
