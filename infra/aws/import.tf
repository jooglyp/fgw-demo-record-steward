# The scheduled import: an EventBridge rule starts a Step Functions state machine, the
# state machine runs one ECS task and waits for it, and the execution ends.
#
# The task runs `record-steward import`. It reads the ledger export page by page, decides
# each record and exits 0 once the import waits for a reviewer with its change set. It
# writes nothing to the catalog. A reviewer approves through the API, and the worker
# service applies the approved changes.

resource "aws_ecs_task_definition" "scheduled_import" {
  family                   = "${var.name}-import"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = var.import_task_cpu
  memory                   = var.import_task_memory
  execution_role_arn       = aws_iam_role.execution.arn
  task_role_arn            = aws_iam_role.task.arn

  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  volume {
    name = "tmp"
  }

  # No health check: the task runs once and its exit code is the result.
  container_definitions = jsonencode([{
    name                   = "import"
    image                  = local.image
    essential              = true
    command                = ["record-steward", "import", "--user", var.import_identity]
    user                   = "10001:10001"
    readonlyRootFilesystem = true
    stopTimeout            = 30
    environment            = local.common_environment
    secrets                = local.secrets
    mountPoints            = [{ sourceVolume = "tmp", containerPath = "/tmp", readOnly = false }]
    linuxParameters        = { capabilities = { drop = ["ALL"] }, initProcessEnabled = true }
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        "awslogs-group"         = aws_cloudwatch_log_group.app["import"].name
        "awslogs-region"        = var.region
        "awslogs-stream-prefix" = "import"
      }
    }
  }])
}

# -- state machine --------------------------------------------------------------------
resource "aws_cloudwatch_log_group" "state_machine" {
  name              = "/aws/vendedlogs/states/${var.name}-import"
  retention_in_days = var.log_retention_days
}

resource "aws_sfn_state_machine" "scheduled_import" {
  name     = "${var.name}-import"
  role_arn = aws_iam_role.state_machine.arn
  type     = "STANDARD"

  # One state. A task that exits non-zero fails the execution. There is no retry here: an
  # import that stopped part way is resumed by an operator from its last finished page.
  definition = jsonencode({
    Comment        = "Run one import task and wait for it. Synthetic data."
    StartAt        = "RunImport"
    TimeoutSeconds = var.import_timeout_seconds
    States = {
      RunImport = {
        Type     = "Task"
        Resource = "arn:${data.aws_partition.current.partition}:states:::ecs:runTask.sync"
        Parameters = {
          LaunchType      = "FARGATE"
          PlatformVersion = "LATEST"
          Cluster         = aws_ecs_cluster.this.arn
          TaskDefinition  = aws_ecs_task_definition.scheduled_import.arn
          NetworkConfiguration = {
            AwsvpcConfiguration = {
              Subnets        = var.private_subnet_ids
              SecurityGroups = [aws_security_group.tasks.id]
              AssignPublicIp = "DISABLED"
            }
          }
        }
        End = true
      }
    }
  })

  logging_configuration {
    log_destination        = "${aws_cloudwatch_log_group.state_machine.arn}:*"
    include_execution_data = false
    level                  = "ERROR"
  }

  depends_on = [aws_iam_role_policy.state_machine]
}

# -- schedule -------------------------------------------------------------------------
resource "aws_cloudwatch_event_rule" "scheduled_import" {
  name                = "${var.name}-import"
  description         = "Starts the import state machine on a schedule. Created disabled by default."
  schedule_expression = var.import_schedule_expression
  state               = var.import_schedule_enabled ? "ENABLED" : "DISABLED"
}

resource "aws_cloudwatch_event_target" "scheduled_import" {
  rule     = aws_cloudwatch_event_rule.scheduled_import.name
  arn      = aws_sfn_state_machine.scheduled_import.arn
  role_arn = aws_iam_role.schedule.arn
}
