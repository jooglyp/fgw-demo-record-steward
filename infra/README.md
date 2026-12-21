# Infrastructure example

Status: **scaffolded and validated**. The Terraform under `infra/aws` passes `terraform fmt -check`, `terraform init -backend=false` and `terraform validate`. It has never been planned or applied. No state file, account id or credential exists for it, and nothing in this repository runs in a cloud account.

```bash
make infra-check    # format check, init without a backend, validate
```

## What the AWS example describes

| Resource | File | Notes |
| --- | --- | --- |
| ECR repository | `main.tf` | Immutable tags, scan on push, keeps the last 20 images |
| ECS cluster, two services | `main.tf` | Fargate. API and worker from one image. Non-root user, read-only root file system, all Linux capabilities dropped, container health checks, 30 second stop timeout |
| Deployment safety | `main.tf` | 100 percent minimum healthy, circuit breaker with rollback |
| Import task definition | `import.tf` | The same image with the command `record-steward import`. Runs once and exits. No service keeps it alive |
| Step Functions state machine | `import.tf` | One state: run the import task with `ecs:runTask.sync`, wait for it, end. A non-zero exit fails the execution. No retry |
| EventBridge schedule rule | `import.tf` | Starts the state machine on a cron expression. Created disabled unless `import_schedule_enabled` is true |
| Internal load balancer | `network.tf` | HTTPS listener, target health on `/readyz` |
| Security groups | `network.tf` | Load balancer to API on 8080; tasks to Postgres on 5432; HTTPS out for image pulls, logs and secrets |
| IAM roles | `iam.tf` | Four roles, listed below |
| Log groups | `main.tf`, `import.tf` | One per service, one for the import task, one for the state machine. Retention set by a variable |
| Streaming example | `streaming.tf` | Off unless `streaming_example_enabled` is true. An IoT Core rule, a Kinesis stream, a queue for messages the rule could not deliver, a notification topic and the rule's role. Nothing in the application reads them yet |

The IAM roles:

| Role | Used by | May do |
| --- | --- | --- |
| Execution | ECS, to start any task | Pull this image, write these log groups, read one secret |
| Task | The API, the worker and the import task | Nothing. The application calls no AWS API |
| State machine | Step Functions | Run this one task definition on this cluster, describe and stop tasks on this cluster, pass the execution and task roles to ECS, manage the rule that reports task completion, deliver its own logs |
| Schedule | EventBridge | Start this one state machine |
| Ledger rule (streaming example only) | IoT Core | `kinesis:PutRecord` on one stream and `sqs:SendMessage` on one queue |

Inputs are in `variables.tf`. `example.tfvars` shows their shape with placeholder identifiers that do not exist.

## How the two paths map

Both paths end in the same place: a proposal that waits for a reviewer. Neither writes to the catalog.

The scheduled path has three parts:

1. On the schedule, the state machine runs the import task. The task reads the ledger export page by page, validates and stores each record and saves a checkpoint after each page. When all pages are stored it decides every record that has no decision yet. It exits 0 when the import waits for a reviewer with its change set. It applies nothing.
2. A reviewer reads the change set on the status page and approves or rejects it through the API. The reviewer must not be the identity that started the import. A scheduled import is started as the demo identity in `import_identity`, so any reviewer can decide.
3. The worker service applies the approved proposals, each one once. It runs all the time because an approval expires after 15 minutes by default.

The live path, as implemented:

1. A producer posts one event per record update to `POST /api/events` on the API service.
2. The API checks the size of the body and keeps the event in the inbox table before it answers. An event id that was seen before is not stored again.
3. The worker service leases events from the inbox, decides each record, and marks the event done, queues it again with a count of attempts, or moves it to the dead letters after three attempts.

Both paths read and write the same Postgres database, and a worker claims a job or an event with a lease, so several workers can run.

## The streaming variant, and when a simpler queue is enough

`streaming.tf` describes where the events could come from. A depot ledger publishes record updates to an MQTT topic. An IoT Core rule copies each message to a Kinesis stream, with the depot code as the partition key so that the updates of one record stay in order. A message the rule cannot deliver goes to an SQS queue. An SNS topic is there for notifications to operators.

Two pieces are **design only** and have not been written:

- **The consumer.** A process that reads the stream in order per shard and calls the same ingest function the API calls. It would checkpoint its position in the stream only after the inbox has stored the event. The inbox already ignores an event id it has seen, so reading a batch twice after a restart adds nothing.
- **The notification adapter.** Today a notification is a row in a database table, which the status page polls, and a line in a local file. An adapter would also publish it to the topic. Publishing must happen after the row is stored, and a subscriber must expect to see a notification twice.

A stream is worth its cost when several consumers need the same events, when the producer is a fleet of devices that speak MQTT, when events must be replayed from the transport itself, or when the volume is far above what one database table takes. None of that is true for this demo. One producer sends tens of events, and the application keeps every event in its own inbox table, which already gives it replay, duplicate detection, attempts and dead letters. For that, the HTTP endpoint in front of the inbox is enough. If the producer could not reach the API directly, a single SQS queue with a redrive policy would be the next step: it gives buffering and at-least-once delivery with far less to operate than a stream. A FIFO queue with the record id as the message group would keep one record's updates in order. The application does not depend on that order, because it compares the version of a record with the last version it decided and ignores an older one.

## What it leaves out

- **Network.** It expects an existing VPC and private subnets.
- **Database.** It expects an existing Postgres instance, its security group and a Secrets Manager secret holding the connection URL.
- **Certificate and sign-in.** It expects an ACM certificate. The demo has no sign-in: it trusts a request header that names a demo user. A real deployment needs sign-in in front of the status page, the API and the MCP endpoint, and the reviewer's identity must come from that sign-in.
- **The ledger.** The application reads the ledger export and the events from files in the image, which stand in for an external system. A real source needs an adapter behind the same interface, with its own credentials.
- **The stream consumer and the notification adapter.** Described above. Design only.
- **Remote state and a deployment pipeline.** There is no backend block and no job that plans or applies. The next section says what a pipeline would look like.
- **Language model.** The image carries the offline profile and the `rules` matching mode, where every ambiguous record goes to a person. The assisted modes need a model endpoint configured through the model adapter settings.
- **Alarms.** Nothing pages a person when a scheduled execution fails, when the dead letters grow or when a change set waits for approval.

## Delivery, sign-in and storage (design only)

None of this was built or run.

- **Delivery.** A pull request runs the CI workflow in this repository, which needs no credentials. On merge, a build job would assume an AWS role through GitHub's OIDC provider, with the role's trust policy limited to this repository and the main branch, and push an image tagged with the commit id. No long-lived key is stored in GitHub. A person approves the deployment in a protected environment, and only then a job plans and applies with the new image tag. This needs remote state with locking and separate roles for plan and apply.
- **Sign-in.** OIDC sign-in at the load balancer, with the user and groups passed to the API as verified claims. The reviewer named in an approval would come from that claim in place of the demo header.
- **Storage by purpose.** Postgres holds everything that must be consistent with a catalog change: records, decisions, proposals, approvals, effects, the inbox and the audit trail. Evaluation reports and accepted baselines would go to a versioned S3 bucket written by the pipeline's role. A key-value table such as DynamoDB was considered for the inbox and left out, because the duplicate check and the stored decision are in one transaction with the record row, and a second store would split it. No vector index is needed, because nothing is retrieved by similarity.

## Deploy, roll back and tear down

These steps are written for a reader who wants to try the example in their own account. They were not run for this repository. Applying creates resources that cost money.

Prerequisites: an AWS account and credentials outside this repository, a VPC with two private subnets that can reach ECR, CloudWatch Logs and Secrets Manager, a Postgres instance with its security group, a secret holding `postgresql+psycopg://...`, and an ACM certificate.

```bash
cd infra/aws
cp example.tfvars my.tfvars            # replace every placeholder; my.tfvars is not committed
terraform init                         # add a backend block first if state should be remote

# 1. Registry first, so there is somewhere to push the image.
terraform apply -var-file=my.tfvars -target=aws_ecr_repository.app
docker build -t <repository_url>:<commit-id> ../..
docker push <repository_url>:<commit-id>

# 2. Everything else, from a saved plan.
terraform plan -var-file=my.tfvars -var image_tag=<commit-id> -out=change.tfplan
#    Manual approval boundary: a person reads the plan before it is applied.
terraform apply change.tfplan

# 3. One import by hand, before the schedule is switched on.
aws stepfunctions start-execution --state-machine-arn <import_state_machine_arn>
```

Switch the schedule on by applying again with `import_schedule_enabled = true`.

Roll back: apply again with the previous commit id as `image_tag`. Tags are immutable and the registry keeps the last 20 images. A deployment whose tasks fail their health checks is stopped by the circuit breaker without anyone acting. Rolling back the image does not undo catalog changes. Those are rows in the database, each one tied to the proposal and the approval it came from, and they change only through a new approved proposal.

Tear down: `terraform destroy -var-file=my.tfvars`. The ECR repository must be emptied first. The database, the secret, the certificate and the network were not created here and are not removed.

Cost drivers, without amounts: three always-on Fargate tasks at the default counts, the load balancer, NAT or VPC endpoints for outbound HTTPS, log ingestion, one short Fargate task for each scheduled import, and the database that is out of scope here. State machine executions and schedule rules are a small part. With the streaming example on, add the stream, which is billed while it exists, and IoT Core messages.

## The same design on other clouds

This mapping is **design only**. Nothing here was built or run on Azure or Google Cloud.

| Concern | AWS (this example) | Azure | Google Cloud |
| --- | --- | --- | --- |
| Image registry | ECR | Container Registry | Artifact Registry |
| Run the API without managing servers | ECS on Fargate | Container Apps | Cloud Run |
| Run the worker loop | ECS service on Fargate | Container Apps with a minimum of one replica | Cloud Run worker pools or GKE Autopilot |
| Run one import to completion | ECS task on Fargate | Container Apps jobs | Cloud Run jobs |
| Schedule for the import | EventBridge schedule rule | The cron trigger of a Container Apps job | Cloud Scheduler |
| Workflow that starts the task and waits for it | Step Functions | Logic Apps or Durable Functions | Workflows |
| Device or system messages over MQTT | IoT Core | IoT Hub, or Event Grid with its MQTT broker | An MQTT broker run by the team, or a partner service |
| Ordered, replayable event stream | Kinesis Data Streams | Event Hubs | Pub/Sub with ordering keys |
| Simple queue with redrive | SQS with a dead-letter queue | Service Bus queue with dead-lettering | Pub/Sub subscription with a dead-letter topic |
| Notifications to operators | SNS | Event Grid or Notification Hubs | Pub/Sub with a push subscription |
| HTTPS entry point | Application Load Balancer, internal | Application Gateway or Container Apps ingress | Internal Application Load Balancer |
| Postgres | RDS for PostgreSQL | Azure Database for PostgreSQL flexible server | Cloud SQL for PostgreSQL |
| Secret for the database URL | Secrets Manager | Key Vault | Secret Manager |
| Identity of the running container | Task role and execution role | Managed identity | Service account |
| Logs | CloudWatch Logs | Log Analytics | Cloud Logging |
| Traces | X-Ray through an OpenTelemetry collector | Application Insights through an OpenTelemetry collector | Cloud Trace through an OpenTelemetry collector |
| Health-based rollout | ECS deployment circuit breaker | Container Apps revisions with traffic split | Cloud Run revisions with traffic split |

Three parts of the application need care on any platform:

1. **The worker is a polling loop, not a request handler.** Platforms that scale to zero on HTTP traffic will stop it. It needs an always-on instance, or the hand-off needs to become a push from a queue.
2. **The MCP endpoint rejects unknown host names.** `RECORD_STEWARD_MCP_ALLOWED_HOSTS` must contain the host name clients use to reach the API. The example fills it from `api_host_names` and the load balancer's DNS name.
3. **The import task and the worker read the same job queue.** `record-steward import` queues its run, works the import steps of the queue, and then waits until the import rests (awaiting approval, completed or failed) or its timeout passes. Either process may take a step; a page is recorded once because a job is claimed with a lease and each page ends with a checkpoint. The import command exits non-zero only when the import fails or the timeout passes.
