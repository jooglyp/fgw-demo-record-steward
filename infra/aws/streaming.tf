# Streaming example for the live path. Off by default: every resource has a count.
#
#   depot ledger --MQTT--> IoT Core rule --> Kinesis stream --> consumer --> POST /api/events
#                              |                                   (design only)
#                              +--> SQS queue for messages the rule could not deliver
#
#   SNS topic for operator notifications <-- notification adapter (design only)
#
# What exists in the application today: the API takes events over HTTP and keeps them in its
# own replayable inbox table, and notifications go to a database table and a local file.
# The consumer that reads the stream and the adapter that publishes to the topic have not
# been written. infra/README.md says when this is worth building and when a queue is enough.

locals {
  streaming = var.streaming_example_enabled ? 1 : 0
}

resource "aws_kinesis_stream" "ledger_events" {
  count            = local.streaming
  name             = "${var.name}-ledger-events"
  retention_period = var.stream_retention_hours
  encryption_type  = "KMS"
  kms_key_id       = "alias/aws/kinesis"

  stream_mode_details {
    stream_mode = "ON_DEMAND"
  }
}

# Messages the rule could not put on the stream. A person looks at them; nothing reads the
# queue automatically. This is separate from the application's own dead letters, which hold
# events that arrived but could not be read.
resource "aws_sqs_queue" "undelivered" {
  count                     = local.streaming
  name                      = "${var.name}-undelivered"
  message_retention_seconds = 1209600
  sqs_managed_sse_enabled   = true
}

resource "aws_iot_topic_rule" "ledger_events" {
  count       = local.streaming
  name        = replace("${var.name}_ledger_events", "-", "_")
  description = "Copies ledger record updates to the stream. Synthetic data."
  enabled     = true
  sql         = "SELECT * FROM '${var.ledger_topic_filter}'"
  sql_version = "2016-03-23"

  # One shard per depot code keeps the updates of one record in order, because a record
  # belongs to one depot's ledger.
  kinesis {
    stream_name   = aws_kinesis_stream.ledger_events[0].name
    partition_key = "$${topic(4)}"
    role_arn      = aws_iam_role.ledger_rule[0].arn
  }

  error_action {
    sqs {
      queue_url  = aws_sqs_queue.undelivered[0].url
      role_arn   = aws_iam_role.ledger_rule[0].arn
      use_base64 = false
    }
  }
}

resource "aws_sns_topic" "notifications" {
  count             = local.streaming
  name              = "${var.name}-notifications"
  kms_master_key_id = "alias/aws/sns"
}

# -- role of the rule -------------------------------------------------------------------
data "aws_iam_policy_document" "assume_iot" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["iot.amazonaws.com"]
    }

    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account_id]
    }
  }
}

resource "aws_iam_role" "ledger_rule" {
  count              = local.streaming
  name_prefix        = "${var.name}-rule-"
  assume_role_policy = data.aws_iam_policy_document.assume_iot.json
}

data "aws_iam_policy_document" "ledger_rule" {
  count = local.streaming

  statement {
    sid       = "WriteToTheStream"
    actions   = ["kinesis:PutRecord"]
    resources = [aws_kinesis_stream.ledger_events[0].arn]
  }

  statement {
    sid       = "KeepWhatCouldNotBeDelivered"
    actions   = ["sqs:SendMessage"]
    resources = [aws_sqs_queue.undelivered[0].arn]
  }
}

resource "aws_iam_role_policy" "ledger_rule" {
  count       = local.streaming
  name_prefix = "${var.name}-rule-"
  role        = aws_iam_role.ledger_rule[0].id
  policy      = data.aws_iam_policy_document.ledger_rule[0].json
}
