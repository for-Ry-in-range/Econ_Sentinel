# Econ Sentinel Backend

Backend infrastructure and Lambda functions for Econ Sentinel.

## Architecture

- **Analysis Lambda**: Triggered by S3 events when raw data is uploaded. Calculates risk scores and saves to DynamoDB.
- **API Lambda**: Handles HTTP requests for dashboard data and alert preferences.
- **DynamoDB Tables**: 
  - `risk_scores`: Stores calculated risk scores
  - `user_alert_rules`: Stores user alert preferences
- **API Gateway**: REST API endpoint for frontend
- **Shared layer**: `shared/` is packaged as a Lambda layer so it can be used by both Lambda functions

## Project Structure

```
backend/
├── infrastructure/          # AWS CDK infrastructure code
│   ├── app.py              # CDK app entry point
│   ├── econ_sentinel_stack.py  # Main stack definition
│   ├── requirements.txt    # CDK dependencies
│   └── cdk.json            # CDK configuration
├── lambdas/
│   ├── analysis/           # Analysis Lambda function
│   │   ├── handler.py
│   │   └── requirements.txt
│   └── api/                # API Lambda function
│       ├── handler.py
│       └── requirements.txt
└── shared/                 # Shared utilities
    ├── risk_calculator.py   # Risk calculation logic
    ├── composite_index.py   # Combines every metric's score into one stress index
    ├── dynamodb_client.py   # DynamoDB operations
    └── data_parser.py       # Data parsing utilities
```

## Setup

### Prerequisites

- Python 3.12+
- AWS CLI configured
- AWS CDK CLI installed: `npm install -g aws-cdk`

### Installation

1. Install CDK dependencies:
```bash
cd infrastructure
pip install -r requirements.txt
```

2. Install Lambda dependencies:
```bash
cd ../lambdas/analysis
pip install -r requirements.txt -t .

cd ../api
pip install -r requirements.txt -t .
```

### Deployment

1. Bootstrap CDK (first time only):
```bash
cd infrastructure
cdk bootstrap
```

2. Deploy the stack:
```bash
cdk deploy
```
   The `shared/` folder is deployed as a Lambda layer (`econ-sentinel-shared`). At synth time
   the stack copies it into `infrastructure/.layer_build/python/shared` (gitignored) and
   attaches the layer to both Lambdas, so there's nothing to copy by hand.

3. Note the API endpoint URL from the stack outputs.

4. Backfill history (once, after the first deploy and after pushing the ingestion image).
   Before the backfill, every metric shows "Not enough history" until the daily job has built up
   enough points. The backfill fetches 400 days of FRED history and never sends alert emails.
```bash
TASK_DEF=$(aws ecs list-task-definitions --family-prefix EconSentinelBackendIngestionTaskDef \
  --sort DESC --max-items 1 --query 'taskDefinitionArns[0]' --output text)
SUBNET=$(aws ec2 describe-subnets --filters "Name=tag:aws-cdk:subnet-name,Values=Public" \
  "Name=tag:aws:cloudformation:stack-name,Values=EconSentinelBackend" \
  --query 'Subnets[0].SubnetId' --output text)

aws ecs run-task --cluster econ-sentinel --launch-type FARGATE --task-definition "$TASK_DEF" \
  --network-configuration "awsvpcConfiguration={subnets=[$SUBNET],assignPublicIp=ENABLED}" \
  --overrides '{"containerOverrides":[{"name":"IngestionContainer","command":["-m","ingestion.backfill","--days","400"]}]}'
```
   It writes one file per series under `backfill/fred/`, so the analysis Lambda scores each
   series oldest first. It's safe to run again: rows are keyed by (metric, observation date)
   and get overwritten with the same scores. Port of LA data has no history to backfill.

## API Endpoints

Every endpoint requires a Cognito login. Send the signed-in user's ID token as
`Authorization: <id token>`. API Gateway rejects requests without a valid token (401) before
they reach the Lambda. The user ID comes only from the token's `sub` claim, so a user can
only read and change their own alert rules.

### Dashboard Endpoints

- `GET /scores/latest?metric={metric}` - Get latest risk score for a metric
- `GET /scores?metric={metric}&start={date}&end={date}` - Get time series of scores
- `GET /metrics` - Get list of all available metrics

### Alert Endpoints

- `GET /alerts` - Get the signed-in user's alert rules
- `PUT /alerts` - Create/update an alert rule for the signed-in user
  ```json
  {
    "metric": "initial_jobless_claims",
    "threshold": 15.0,
    "enabled": true,
    "email": "you@example.com"
  }
  ```
- `DELETE /alerts/{metric}` - Delete one of the signed-in user's alert rules

For most metrics, `threshold` is a percent change from the 30-day average. For
`composite_stress_index` it's a score from 0 to 100 (anything outside that range is rejected).

## Risk Calculation

Risk scores are calculated based on percent change from the average of the 30 days before
each observation (not the 30 days before today, so historical observations are scored
against their own history):

- **Normal**: < 5% change (risk score: 0-30)
- **Warning**: 5% to 15% change (risk score: 31-70)
- **Critical**: > 15% change (risk score: 71-100)
- **Insufficient data**: fewer than 3 earlier points in the window. No risk score or percent change is stored.

Each observation is scored once. When the daily job fetches a value that's already saved
(a weekly series is fetched about 5 times), it's skipped. If FRED revises the value, it's
rescored without alerting again.

Alert emails are only sent for warning/critical scores, and never for:
- files from the backfill (`"backfill": true` in the payload)
- revised values of an observation that was already scored
- observations older than 10 days (`ALERT_MAX_AGE_DAYS` in the analysis handler)

## Composite Stress Index

One 0-100 number for the whole economy, named `composite_stress_index`.
It's the weighted average of every other metric's latest risk score.

Composite alerts work differently from the other metrics. The rule's threshold is a score,
and an email is only sent when the index moves from below the threshold to at or above it.
A user is not emailed again while the index stays above their threshold; they're emailed
again if it drops below and later comes back up.

## Environment Variables

Lambda functions use these environment variables (set automatically by CDK):

- `RISK_SCORES_TABLE_NAME`: DynamoDB table for risk scores
- `ALERT_RULES_TABLE_NAME`: DynamoDB table for alert rules
- `RAW_DATA_BUCKET_NAME`: S3 bucket for raw data
- `SES_SENDER_EMAIL`: "From" address for user-facing risk alert emails
- `OPS_ALERT_EMAIL` (optional, set before `cdk deploy`): ops email address where Lambda 
  errors found by Cloudwatch alarms are emailed to

## Authentication

Authentication uses a Cognito user pool (email sign-in with email verification), defined in
the CDK stack. Every API Gateway route has a Cognito authorizer attached, and the API Lambda
reads the user ID from `requestContext.authorizer.claims.sub`. The `UserPoolId` and
`UserPoolClientId` stack outputs are what the frontend needs (see `frontend/README.md`).

## Development

### Unit Tests

```bash
pip install -r requirements-dev.txt     # from the repo root
cd backend && python -m pytest tests    # backend
cd .. && python -m pytest ingestion/tests   # ingestion, from the repo root
```

### Local Testing

For local Lambda testing, you can use AWS SAM or test directly:

```python
# Test analysis Lambda
from lambdas.analysis.handler import lambda_handler
event = {
    "Records": [{
        "s3": {
            "bucket": {"name": "test-bucket"},
            "object": {"key": "test/data.json"}
        }
    }]
}
lambda_handler(event, None)
```

### Testing API Lambda

Use a local API Gateway simulator or test directly:

```python
from lambdas.api.handler import lambda_handler
event = {
    "httpMethod": "GET",
    "path": "/scores/latest",
    "queryStringParameters": {"metric": "initial_jobless_claims"},
    "headers": {},
    # Stands in for what the Cognito authorizer adds in production
    "requestContext": {"authorizer": {"claims": {"sub": "test-user"}}}
}
lambda_handler(event, None)
```

## Next Steps

- [x] Implement alert dispatch logic (SES integration)
- [x] Add Cognito authentication
- [x] Add CloudWatch alarms for error monitoring
- [x] Add unit tests
- [ ] Optimize DynamoDB queries with caching
