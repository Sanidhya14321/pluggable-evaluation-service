# AWS console setup

The live project uses **Asia Pacific (Sydney), ap-southeast-2** because the AWS account restricts Oregon. Render and Neon use Singapore. The AWS Free Plan budget `evalsvc-free-plan-credit-usage` tracks $100 of usage before credits and sends alerts at 25%, 50%, and 80%. The Free Plan console does not expose the CloudWatch billing preference for this account. Stop the instance and release its Elastic IP after the review.

1. Open **Billing and Cost Management → Budgets → Create budget → Customize → Cost budget**. Pick the review period and limit in USD. Add actual-cost alerts at 25%, 50%, and 80%, each sent to your email. For a gross-usage threshold, exclude credits from the budget's cost types. In **Billing preferences**, enable CloudWatch billing alerts. In **CloudWatch → Alarms → Create alarm** in **US East (N. Virginia)**, choose **Billing → Total Estimated Charge**, set the USD threshold, and confirm the SNS email subscription. AWS budgets alert on measured cost. EC2, storage, and public IPv4 can accrue costs.
2. Open **EC2 → Security Groups → Create security group**. Use the same VPC as the instance. Add TCP 80 and 443, source `0.0.0.0/0`. Add matching IPv6 rules only if configuring IPv6 and publishing AAAA records. Keep outbound enabled for Systems Manager, ACME, Neon, GHCR, and the LLM provider. Leave port 22 absent.
3. Open **IAM → Roles → Create role → AWS service → EC2**. Attach `AmazonSSMManagedInstanceCore`. Add an inline policy allowing `ssm:GetParameter` only on `arn:aws:ssm:ap-southeast-2:ACCOUNT:parameter/evalsvc/*`. If using a customer-managed KMS key for these parameters, add `kms:Decrypt` on that key, conditioned on the SSM service and parameter context. CloudWatch collection, if enabled, needs the CloudWatch agent policy.
4. Open **EC2 → Instances → Launch instances**. Choose Amazon Linux 2023 **x86_64**, `c7i-flex.large` (or `m7i-flex.large` with 8 GiB), 30 GiB gp3 with encryption, and **Proceed without a key pair**. In **Advanced details**, choose the instance profile, **IMDSv2 Required**, and leave detailed monitoring disabled. Use a public subnet with a route to an internet gateway and the security group from step 2. Review the estimate before launching.
5. Open **EC2 → Elastic IPs → Allocate Elastic IP address**, then **Actions → Associate**. Point `rag`, `chat`, `ml`, `assistant`, `echo-ok`, and `echo-fail` A records at that address. With `sslip.io`, use `DOMAIN=<elastic-ip>.sslip.io` and verify all six names before deployment.
6. Open **Systems Manager → Parameter Store → Create parameter**. Under `/evalsvc/`, add `DATABASE_URL` (assistant role), `INTERNAL_SERVICE_KEY`, `GHCR_READ_TOKEN`, and `LLM_API_KEY` as **SecureString**. Add `LLM_BASE_URL`, `LLM_MODEL` and a positive `LLM_DAILY_TOKEN_BUDGET` as String. The GHCR token needs `read:packages` and access to the five packages. Private Hugging Face build inputs are fetched in GitHub Actions, so set `HF_TOKEN` there as a read-only secret only when needed.
7. Open **EC2 → Instances → Connect → Session Manager**. Confirm the instance is managed. Create the non-secret stack settings as root, substituting your actual owner, token username, and domain.

   ```sh
   sudo install -d -m 0700 /etc/evalsvc
   sudo tee /etc/evalsvc/stack.env >/dev/null <<'ENV'
   AWS_REGION=ap-southeast-2
   DOMAIN=YOUR_DOMAIN
   IMAGE_OWNER=sanidhya14321
   GHCR_USER=YOUR_GITHUB_USERNAME
   # For the Gemini model used by this project:
   LLM_REASONING_EFFORT=minimal
   ENV
   sudo chmod 0600 /etc/evalsvc/stack.env
   ```

8. Open **IAM → Identity providers → Add provider → OpenID Connect**. Use `https://token.actions.githubusercontent.com` and audience `sts.amazonaws.com`. Reuse the provider if it already exists. Create a role with the following trust policy, replacing `ACCOUNT`. For a different repository, check its subject claim prefix with `gh api repos/{owner}/{repo}/actions/oidc/customization/sub` and scope it to the deployment branch.

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [{
       "Effect": "Allow",
       "Principal": {"Federated": "arn:aws:iam::ACCOUNT:oidc-provider/token.actions.githubusercontent.com"},
       "Action": "sts:AssumeRoleWithWebIdentity",
       "Condition": {"StringEquals": {
         "token.actions.githubusercontent.com:aud": "sts.amazonaws.com",
         "token.actions.githubusercontent.com:sub": "repo:Sanidhya14321@163896084/pluggable-evaluation-service@1475437408:ref:refs/heads/main"
       }}
     }]
   }
   ```

9. Limit `ssm:SendCommand` to the AWS-managed document and this single instance. Allow reading the command status. Replace `ACCOUNT` and `INSTANCE_ID`.

   ```json
   {
     "Version": "2012-10-17",
     "Statement": [
       {"Effect": "Allow", "Action": "ssm:SendCommand", "Resource": [
         "arn:aws:ssm:ap-southeast-2::document/AWS-RunShellScript",
         "arn:aws:ec2:ap-southeast-2:ACCOUNT:instance/INSTANCE_ID"
       ]},
       {"Effect": "Allow", "Action": "ssm:GetCommandInvocation", "Resource": "*"}
     ]
   }
   ```

10. Record the instance ID and role ARN for GitHub Actions. After the review, disable production deploys, stop the instance and release the Elastic IP. The gp3 volume and any snapshots may still incur charges. Preserve required data before removing storage.
