# Talking to AWS (S3 for files, SES for email): the service names boto3 knows
# and how long a call may take before it fails instead of hanging a request.

S3_SERVICE = "s3"
SES_SERVICE = "sesv2"
AWS_CONNECT_TIMEOUT_SECONDS = 5
AWS_READ_TIMEOUT_SECONDS = 30
# Attempts per call, the first included (botocore's "standard" retry mode).
AWS_MAX_ATTEMPTS = 3
AWS_RETRY_MODE = "standard"
