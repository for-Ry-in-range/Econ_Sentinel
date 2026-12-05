# Econ Sentinel Frontend

React + Vite dashboard for Econ Sentinel. Users sign up and sign in with Amazon Cognito, view
risk scores and composite stress index, and edit their email alert rules.

The site lives in a private S3 bucket and is served through CloudFront. Both are created by the
backend CDK stack (`backend/infrastructure/econ_sentinel_stack.py`), so backend must be deployed first.

## Project Structure

```
frontend/
├── index.html
├── vite.config.js
└── src/
    ├── main.jsx            # Entry point
    ├── App.jsx             # Shows the sign-in form or the dashboard
    ├── config.js           # Reads VITE_* settings; metric labels and severity colors
    ├── api/client.js       # API Gateway client (connection from the frontend to the backend)
    ├── auth/               # Cognito sign up / sign in / session handling
    └── components/         # Dashboard, score cards, charts, alerts manager
```

## Prerequisites

- Node.js 18+ and npm
- The backend stack deployed (`cdk deploy` in `backend/infrastructure`)
- AWS CLI configured for the same account and region (only needed to deploy)

## Configuration

The app reads four settings at **build time** from environment variables. Create
`frontend/.env.local` (gitignored) with values from the backend stack outputs:

```bash
VITE_API_URL=https://xxxxxxxxxx.execute-api.us-east-1.amazonaws.com/prod/   # API Gateway endpoint
VITE_USER_POOL_ID=us-east-1_xxxxxxxxx                                       # Cognito user pool ID
VITE_USER_POOL_CLIENT_ID=xxxxxxxxxxxxxxxxxxxxxxxxxx                          # UserPoolClientId
VITE_AWS_REGION=us-east-1                                                   # AWS region it's deployed to
```

To print the outputs again:

```bash
aws cloudformation describe-stacks --stack-name EconSentinelBackend \
  --query 'Stacks[0].Outputs[].[OutputKey,OutputValue]' --output table
```

If `VITE_API_URL`, `VITE_USER_POOL_ID` or `VITE_USER_POOL_CLIENT_ID` is missing, the app shows a
configuration message instead of the sign-in form. Vite bakes these values into the build, so
rebuild after changing them.

## Local Development

```bash
cd frontend
npm install
npm run dev        # http://localhost:5173
```

The local dev server talks to the deployed API and Cognito user pool, so sign in with a real
account (or sign up; Cognito emails a verification code).

## Build

```bash
npm run build      # outputs to dist/
npm run preview    # optional: serve dist/ locally to check the build
```

## Deploy

1. Build with the production `.env.local` in place (see above):
   ```bash
   npm run build
   ```

2. Upload `dist/` (folder holding all the website's files) to the site bucket.
   `--delete` removes files from old builds:
   ```bash
   SITE_BUCKET=$(aws cloudformation describe-stacks --stack-name EconSentinelBackend \
     --query "Stacks[0].Outputs[?OutputKey=='SiteBucketName'].OutputValue" --output text)

   aws s3 sync dist/ "s3://$SITE_BUCKET" --delete
   ```

3. Invalidate the CloudFront cache so users get the new build right away:
   ```bash
   DIST_ID=$(aws cloudfront list-distributions \
     --query "DistributionList.Items[?Comment=='Econ Sentinel frontend'].Id" --output text)

   aws cloudfront create-invalidation --distribution-id "$DIST_ID" --paths "/*"
   ```

4. Open the site at `https://<CloudFrontDomainName>` (stack output).

CloudFront serves `index.html` for 403/404 responses, so reloading the page on any path still
loads the app.
