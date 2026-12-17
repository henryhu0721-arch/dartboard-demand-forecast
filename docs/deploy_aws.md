# Run the forecast as a scheduled batch job on AWS Fargate

Everything below runs in AWS CloudShell (the terminal icon in the AWS console), which already has the AWS CLI and Docker. The commands use whichever Region CloudShell was opened in; nothing here is Region-specific. They assume the account still has its default VPC.

What gets created: an image in ECR, an S3 bucket for outputs, two IAM roles, a CloudWatch log group, an ECS cluster and task definition, and an EventBridge schedule. The last section deletes all of it.

## 0. Variables

```bash
export AWS_REGION=${AWS_REGION:-$(aws configure get region)}   # CloudShell sets this already
ACCOUNT=$(aws sts get-caller-identity --query Account --output text)
NAME=dartboard-forecast
ECR=$ACCOUNT.dkr.ecr.$AWS_REGION.amazonaws.com
BUCKET=$NAME-$ACCOUNT
```

CloudShell forgets variables when the session ends. Run this block again if you come back later. `echo $AWS_REGION $ACCOUNT` should print a Region and a 12-digit number.

## 1. Build and test the image

```bash
git clone https://github.com/henryhu0721-arch/dartboard-demand-forecast.git
cd dartboard-demand-forecast
docker build -t $NAME .
docker run --rm $NAME
```

The last command runs the whole job on the built-in sample data. Look for `forecast published` in the log.

## 2. Push the image to ECR

```bash
aws ecr create-repository --repository-name $NAME
aws ecr get-login-password | docker login --username AWS --password-stdin $ECR
docker tag $NAME $ECR/$NAME:v1
docker push $ECR/$NAME:v1
```

## 3. Bucket for the outputs

```bash
aws s3 mb s3://$BUCKET
```

## 4. Two roles

The execution role lets ECS pull the image and write logs. The task role is what the code itself may do: write to this one bucket and nothing else.

```bash
cat > trust.json <<'JSON'
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"ecs-tasks.amazonaws.com"},"Action":"sts:AssumeRole"}]}
JSON
aws iam create-role --role-name ${NAME}-exec --assume-role-policy-document file://trust.json
aws iam attach-role-policy --role-name ${NAME}-exec --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy
aws iam create-role --role-name ${NAME}-task --assume-role-policy-document file://trust.json
aws iam put-role-policy --role-name ${NAME}-task --policy-name write-outputs --policy-document \
  "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"s3:PutObject\",\"Resource\":\"arn:aws:s3:::$BUCKET/*\"}]}"
```

## 5. Log group, cluster, task definition

```bash
aws logs create-log-group --log-group-name /ecs/$NAME
aws ecs create-cluster --cluster-name $NAME
cat > taskdef.json <<JSON
{
  "family": "$NAME",
  "networkMode": "awsvpc",
  "requiresCompatibilities": ["FARGATE"],
  "cpu": "512",
  "memory": "1024",
  "executionRoleArn": "arn:aws:iam::$ACCOUNT:role/${NAME}-exec",
  "taskRoleArn": "arn:aws:iam::$ACCOUNT:role/${NAME}-task",
  "containerDefinitions": [{
    "name": "forecast",
    "image": "$ECR/$NAME:v1",
    "essential": true,
    "environment": [{"name": "OUTPUT_S3", "value": "s3://$BUCKET/runs"}],
    "logConfiguration": {"logDriver": "awslogs", "options": {
      "awslogs-group": "/ecs/$NAME", "awslogs-region": "$AWS_REGION", "awslogs-stream-prefix": "run"}}
  }]
}
JSON
aws ecs register-task-definition --cli-input-json file://taskdef.json
```

## 6. Run it once

```bash
SUBNET=$(aws ec2 describe-subnets --filters Name=default-for-az,Values=true --query 'Subnets[0].SubnetId' --output text)
SG=$(aws ec2 describe-security-groups --filters Name=group-name,Values=default --query 'SecurityGroups[0].GroupId' --output text)
TASK=$(aws ecs run-task --cluster $NAME --launch-type FARGATE --task-definition $NAME \
  --network-configuration "awsvpcConfiguration={subnets=[$SUBNET],securityGroups=[$SG],assignPublicIp=ENABLED}" \
  --query 'tasks[0].taskArn' --output text)
aws ecs wait tasks-stopped --cluster $NAME --tasks $TASK
aws ecs describe-tasks --cluster $NAME --tasks $TASK --query 'tasks[0].[stoppedReason,containers[0].exitCode]'
aws logs tail /ecs/$NAME --since 15m
aws s3 ls s3://$BUCKET/runs/
```

Exit code 0 and three files in the bucket (`metrics.json`, `forecast.csv`, `model.json`) mean it worked. The public IP is only there so the task can pull the image without a NAT gateway; nothing listens on it.

## 7. Schedule it weekly

```bash
cat > trust-scheduler.json <<'JSON'
{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"scheduler.amazonaws.com"},"Action":"sts:AssumeRole"}]}
JSON
aws iam create-role --role-name ${NAME}-scheduler --assume-role-policy-document file://trust-scheduler.json
aws iam put-role-policy --role-name ${NAME}-scheduler --policy-name run-task --policy-document \
  "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Action\":\"ecs:RunTask\",\"Resource\":\"arn:aws:ecs:$AWS_REGION:$ACCOUNT:task-definition/$NAME:*\"},{\"Effect\":\"Allow\",\"Action\":\"iam:PassRole\",\"Resource\":[\"arn:aws:iam::$ACCOUNT:role/${NAME}-exec\",\"arn:aws:iam::$ACCOUNT:role/${NAME}-task\"]}]}"
sleep 15
aws scheduler create-schedule --name ${NAME}-weekly \
  --schedule-expression "cron(0 6 ? * MON *)" --schedule-expression-timezone "America/Chicago" \
  --flexible-time-window Mode=OFF \
  --target "{\"Arn\":\"arn:aws:ecs:$AWS_REGION:$ACCOUNT:cluster/$NAME\",\"RoleArn\":\"arn:aws:iam::$ACCOUNT:role/${NAME}-scheduler\",\"EcsParameters\":{\"TaskDefinitionArn\":\"arn:aws:ecs:$AWS_REGION:$ACCOUNT:task-definition/$NAME\",\"TaskCount\":1,\"LaunchType\":\"FARGATE\",\"NetworkConfiguration\":{\"awsvpcConfiguration\":{\"Subnets\":[\"$SUBNET\"],\"SecurityGroups\":[\"$SG\"],\"AssignPublicIp\":\"ENABLED\"}}}}"
aws scheduler get-schedule --name ${NAME}-weekly --query '[State,ScheduleExpression]'
```

Creating the schedule succeeds even if the scheduler role cannot run the task. To test the whole path now instead of waiting for Monday, fire the same target once, two minutes from now:

```bash
AT=$(date -u -d '+2 minutes' +%Y-%m-%dT%H:%M:%S)
aws scheduler create-schedule --name ${NAME}-test --schedule-expression "at($AT)" --schedule-expression-timezone UTC \
  --flexible-time-window Mode=OFF --action-after-completion DELETE \
  --target "$(aws scheduler get-schedule --name ${NAME}-weekly --query Target --output json)"
sleep 180
aws ecs describe-tasks --cluster $NAME --tasks $(aws ecs list-tasks --cluster $NAME --desired-status STOPPED --query taskArns --output text) \
  --query 'tasks[].[startedBy,containers[0].exitCode,stoppedAt]' --output text
```

A line that starts with `chronos-schedule/` and has exit code 0 is the scheduled run.

## 8. Delete everything

```bash
aws scheduler delete-schedule --name ${NAME}-weekly
aws ecs deregister-task-definition --task-definition $NAME:1
aws ecs delete-cluster --cluster $NAME
aws logs delete-log-group --log-group-name /ecs/$NAME
aws s3 rb s3://$BUCKET --force
aws ecr delete-repository --repository-name $NAME --force
aws iam delete-role-policy --role-name ${NAME}-scheduler --policy-name run-task
aws iam delete-role --role-name ${NAME}-scheduler
aws iam delete-role-policy --role-name ${NAME}-task --policy-name write-outputs
aws iam delete-role --role-name ${NAME}-task
aws iam detach-role-policy --role-name ${NAME}-exec --policy-arn arn:aws:iam::aws:policy/service-role/AmazonECSTaskExecutionRolePolicy
aws iam delete-role --role-name ${NAME}-exec
```
