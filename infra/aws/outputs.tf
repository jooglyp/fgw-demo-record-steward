output "repository_url" {
  description = "Push the image here."
  value       = aws_ecr_repository.app.repository_url
}

output "api_dns_name" {
  description = "Internal DNS name of the load balancer."
  value       = aws_lb.api.dns_name
}

output "cluster_name" {
  description = "ECS cluster name."
  value       = aws_ecs_cluster.this.name
}

output "log_groups" {
  description = "CloudWatch log group per service and for the import task."
  value       = { for key, group in aws_cloudwatch_log_group.app : key => group.name }
}

output "import_state_machine_arn" {
  description = "State machine that runs one import task. Start an execution by hand to run it outside the schedule."
  value       = aws_sfn_state_machine.scheduled_import.arn
}

output "import_schedule_rule" {
  description = "EventBridge rule that starts the state machine."
  value       = aws_cloudwatch_event_rule.scheduled_import.name
}

output "ledger_stream_name" {
  description = "Kinesis stream of the streaming example, or null when it is off."
  value       = one(aws_kinesis_stream.ledger_events[*].name)
}

output "notification_topic_arn" {
  description = "SNS topic of the streaming example, or null when it is off."
  value       = one(aws_sns_topic.notifications[*].arn)
}
