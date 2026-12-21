variable "name" {
  description = "Prefix for every resource name."
  type        = string
  default     = "fgw-demo-record-steward"
}

variable "region" {
  description = "AWS region."
  type        = string
}

variable "vpc_id" {
  description = "Existing VPC. This example does not create a network."
  type        = string
}

variable "private_subnet_ids" {
  description = "Private subnets for the tasks and the load balancer. At least two."
  type        = list(string)

  validation {
    condition     = length(var.private_subnet_ids) >= 2
    error_message = "Give at least two private subnets in different availability zones."
  }
}

variable "client_cidr_blocks" {
  description = "Networks allowed to reach the internal load balancer."
  type        = list(string)
}

variable "certificate_arn" {
  description = "ACM certificate for the load balancer's HTTPS listener."
  type        = string
}

variable "api_host_names" {
  description = "Host names that clients use to reach the API, for example the name on the certificate. The MCP endpoint rejects requests for any other host. The load balancer's own DNS name is always added."
  type        = list(string)
  default     = []
}

variable "image_tag" {
  description = "Immutable image tag to deploy, for example a git commit id."
  type        = string
}

variable "database_url_secret_arn" {
  description = "Secrets Manager secret that holds the Postgres connection URL. The database is out of scope here."
  type        = string
}

variable "database_security_group_id" {
  description = "Security group of the Postgres instance. A rule is added that lets the tasks connect."
  type        = string
}

variable "api_desired_count" {
  description = "Number of API tasks."
  type        = number
  default     = 2
}

variable "worker_desired_count" {
  description = "Number of worker tasks. Workers lease jobs and events from the database, so several can run."
  type        = number
  default     = 1
}

variable "task_cpu" {
  description = "CPU units per API or worker task."
  type        = number
  default     = 512
}

variable "task_memory" {
  description = "Memory per API or worker task in MiB."
  type        = number
  default     = 1024
}

variable "match_mode" {
  description = "How ambiguous records are decided: rules sends every one to a reviewer, single takes one model opinion, second takes two that must agree. The image carries no language model, so anything but rules needs a model endpoint configured through the model adapter settings."
  type        = string
  default     = "rules"

  validation {
    condition     = contains(["rules", "single", "second"], var.match_mode)
    error_message = "match_mode is one of rules, single, second."
  }
}

variable "import_identity" {
  description = "Demo identity the scheduled import is started as. It must hold the operator role and cannot approve the import it started."
  type        = string
  default     = "operator-1"
}

variable "import_task_cpu" {
  description = "CPU units for the scheduled import task."
  type        = number
  default     = 512
}

variable "import_task_memory" {
  description = "Memory for the scheduled import task in MiB."
  type        = number
  default     = 1024
}

variable "import_schedule_expression" {
  description = "EventBridge schedule for the import, as a cron or rate expression in UTC."
  type        = string
  default     = "cron(0 3 * * ? *)"
}

variable "import_schedule_enabled" {
  description = "Whether the schedule starts imports. The rule is created disabled unless this is true."
  type        = bool
  default     = false
}

variable "import_timeout_seconds" {
  description = "The state machine stops an import task that runs longer than this."
  type        = number
  default     = 1800
}

variable "streaming_example_enabled" {
  description = "Whether streaming.tf creates anything: an IoT rule, a Kinesis stream, a queue for undeliverable messages and a notification topic. Nothing in the application reads them yet."
  type        = bool
  default     = false
}

variable "ledger_topic_filter" {
  description = "MQTT topic filter the depot ledgers publish record updates to. The fourth topic level is the depot code and becomes the partition key."
  type        = string
  default     = "example/ledger/records/+"
}

variable "stream_retention_hours" {
  description = "Hours the stream keeps events, which is how far back a consumer can replay from the stream."
  type        = number
  default     = 72
}

variable "log_retention_days" {
  description = "CloudWatch log retention in days, for the task logs and the state machine log."
  type        = number
  default     = 30
}

variable "tags" {
  description = "Extra tags for every resource."
  type        = map(string)
  default     = {}
}
