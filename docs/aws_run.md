# Deployment record: ECS Fargate, us-east-2

The job in this repository was deployed and run on AWS on 2026-12-17, following [`deploy_aws.md`](deploy_aws.md) step by step in CloudShell. The account ID is replaced by `<account-id>` below.

## What exists

| Resource | Name |
|---|---|
| ECR repository and image | `dartboard-forecast:v1` (431 MB, built in 48 s in CloudShell) |
| S3 bucket | `dartboard-forecast-<account-id>` |
| IAM roles | `dartboard-forecast-exec` (pull image, write logs), `dartboard-forecast-task` (`s3:PutObject` on this bucket only), `dartboard-forecast-scheduler` (`ecs:RunTask` on this task definition, `iam:PassRole` on the two roles) |
| CloudWatch log group | `/ecs/dartboard-forecast` |
| ECS cluster and task definition | `dartboard-forecast`, revision 1, Fargate, 0.5 vCPU, 1 GB |
| EventBridge schedule | `dartboard-forecast-weekly`, `cron(0 6 ? * MON *)`, America/Chicago, enabled |

## Run 1: started by hand with `aws ecs run-task`

```
created  2026-12-17T21:23:26Z
started  2026-12-17T21:23:45Z
stopped  2026-12-17T21:24:12Z   exit code 0   "Essential container in task exited"
```

19 seconds from request to a running container, 27 seconds of run time. Log from CloudWatch:

```
21:23:47 INFO input ok: {'rows': 18720, 'counties': 120, 'weeks': 156, 'first_week': 1, 'last_week': 156}
21:23:47 INFO backtest: WAPE 0.121 (baseline 0.171), bias -0.004, 80% coverage 0.794
21:23:47 INFO wrote /tmp/out/metrics.json
21:23:48 INFO uploaded s3://dartboard-forecast-<account-id>/runs/metrics.json
21:23:48 INFO wrote /tmp/out/forecast.csv
21:23:48 INFO uploaded s3://dartboard-forecast-<account-id>/runs/forecast.csv
21:23:48 INFO uploaded s3://dartboard-forecast-<account-id>/runs/model.json
21:23:48 INFO forecast published: 15720 rows, growth 20.0% a year, damping 1.00
```

Objects in the bucket afterwards:

```
2026-12-17 21:23:49     798507 runs/forecast.csv
2026-12-17 21:23:49       2977 runs/metrics.json
2026-12-17 21:23:49       4139 runs/model.json
```

The run uses the synthetic sample baked into the image (120 counties, 156 weeks), so the numbers are the sample's, not the course data's. All three quality gates passed: WAPE 12.1% against a baseline of 17.1%, total bias -0.4%, 80% interval coverage 79.4%.

## Run 2: started by the scheduler

The weekly schedule would first fire on a Monday, so a one-time schedule with the same target and role was created to fire two minutes later (`at(2026-12-17T21:28:00)`, `--action-after-completion DELETE`). It started a task without any manual step:

```
startedBy  chronos-schedule/dartboard-forecast-...
created    2026-12-17T21:28:35Z
stopped    2026-12-17T21:29:25Z   exit code 0
21:28:59 INFO forecast published: 15720 rows, growth 20.0% a year, damping 1.00
```

This is the check that the scheduler role's permissions are enough. Creating a schedule succeeds even when the role cannot run the task; the failure would only show up at the first firing.

## Known gaps

- Every run writes to the same keys under `runs/`, so a new run overwrites the last one. The next change is a dated prefix per run (`runs/2026-12-21/...`) so that past forecasts can be compared with actuals later.
- The task gets a public IP so it can pull the image without a NAT gateway. Nothing listens on it and the security group has no inbound rule from outside, but in a company VPC this would be a private subnet with VPC endpoints for ECR, S3 and CloudWatch Logs.
- A failed run or a failed quality gate (exit code 2 or 3) is only visible in the log. There is no alarm yet. The natural next step is an EventBridge rule on "ECS Task State Change" with a non-zero exit code, sent to SNS.
- The input is the sample inside the image. A real deployment reads the input from S3, and the task role would need `s3:GetObject` on that prefix.
