"""Create the doctor's login:  python create_doctor.py <username>"""

import sys
from getpass import getpass

from app.doctor_db import DoctorSession, create_tables
from app.services.accounts import create_doctor_user

create_tables()
password = getpass("Password (10+ characters): ")
if len(sys.argv) != 2 or len(password) < 10:
    sys.exit("Give one username and a password of at least 10 characters")
with DoctorSession() as db:
    create_doctor_user(db, username=sys.argv[1], password=password)
print("Doctor login created")
