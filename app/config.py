import os

# Which hospital this desk server belongs to. Sent in sync responses so the
# doctor's laptop knows where a queue came from.
HOSPITAL_ID = os.environ.get("DOCSUB_HOSPITAL_ID", "dev-hospital")
HOSPITAL_NAME = os.environ.get("DOCSUB_HOSPITAL_NAME", "Dev Hospital")
